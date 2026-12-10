"""Issued building permits from the Town and County's public SmartGov searches."""
from __future__ import annotations

from base64 import b64decode
from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

import pdfplumber

from .base import CollectionResult, SourceAccessHold
from ..models import Permit


SEARCH_PATH = "/ApplicationPublic/ApplicationSearchAdvanced"
RUNNER = Path(__file__).with_name("smartgov_issued.cjs")
COUNTY_MIXED_RESIDENTIAL_TYPE = "Residential New Construction (Includes Remodel and Addition)"
PRINCIPAL_DWELLING = re.compile(
    r"\bnew\s+(?:\d[\d,]*\s*-?(?:sf|sq\.?\s*ft\.?)?\s+)?"
    r"(?:sfd|sfr|single[- ]family(?:\s+(?:home|house|residence|dwelling))?|"
    r"(?:principal\s+)?(?:home|house|residence|dwelling))\b",
    re.I,
)
OTHER_SCOPE = re.compile(r"\b(?:addition|remodel|renovation|alteration|adu|guest house|accessory)\b", re.I)


@dataclass(frozen=True)
class SmartGovIssuedCollector:
    name: str
    tenant: str
    hostname: str
    freshness_days: int = 30
    access_hold: bool = False

    @property
    def source_url(self) -> str:
        return "https://" + self.hostname + SEARCH_PATH

    def collect(self, session=None, *, preset: str = "Last 90 Days") -> CollectionResult:
        if self.access_hold:
            raise SourceAccessHold(
                f"Automated SmartGov collection paused. The publisher excludes the search and permit detail "
                f"paths in https://{self.hostname}/robots.txt. An approved source is needed."
            )
        completed = subprocess.run(
            ["node", str(RUNNER), self.tenant, preset],
            capture_output=True,
            check=False,
            timeout=335 if self.tenant in {"county", "laramie"} else 210,
            text=True,
            encoding="utf-8",
        )
        if completed.returncode:
            detail = (completed.stderr or "guest browser exited before collecting").strip()
            raise RuntimeError(f"SmartGov guest collection failed for {self.name}: {detail[:300]}")
        payload = json.loads(completed.stdout)
        rows = payload["permits"]
        scopes = payload["scopes"]
        window = scopes[0]
        if len(rows) != sum(scope["count"] for scope in scopes):
            raise RuntimeError("SmartGov issue-date collection did not reconcile to its source counts")
        covered = ", ".join(scope["type"] for scope in scopes)
        note = (
            f"Official SmartGov issued-date window {window['start']} through {window['end']}. "
            f"Exact building case types: {covered}. "
            "Official permit detail issue dates verified. Unrelated permit types are outside this scope."
        )
        if self.tenant == "county":
            permits, evidence_note = self._county_permits(rows)
            note = f"{note} {evidence_note}"
        else:
            permits = [self._permit(row) for row in rows]
        return CollectionResult(self.name, permits, self.source_url, note)

    def _county_permits(self, rows: list[dict]) -> tuple[list[Permit], str]:
        permits = []
        unverified_dates = 0
        no_document = 0
        for row in rows:
            if row["permitType"] != COUNTY_MIXED_RESIDENTIAL_TYPE:
                raise RuntimeError("Unexpected Teton County permit case type")
            if row.get("issueUnverified"):
                unverified_dates += 1
                continue
            if not row.get("pdfBase64"):
                no_document += 1
                continue
            description = self._county_scope(row)
            if not description:
                continue
            permit = self._permit(row)
            permit.permit_type = "New single-family dwelling"
            permit.raw.update(
                description="New single-family dwelling",
                official_scope_excerpt=description,
                official_permit_pdf=row["pdfUrl"],
            )
            permits.append(permit)
        other_scope = len(rows) - no_document - unverified_dates - len(permits)
        note = (
            f"{len(rows)} official county candidates, {len(permits)} verified new principal single-family "
            f"dwellings, {other_scope} other or unclear scope, {no_document} without a public permit document, "
            f"{unverified_dates} without a reconciled issue date. "
            "County issuance only; the Town of Jackson is a separate issuer."
        )
        return permits, note

    def _county_scope(self, row: dict) -> str | None:
        with pdfplumber.open(BytesIO(b64decode(row["pdfBase64"], validate=True))) as pdf:
            text = pdf.pages[0].extract_text() or ""
        if not text or not text.startswith("Building Permit Teton County, Wyoming") or not re.search(
            rf"^{re.escape(row['number'])} {re.escape(COUNTY_MIXED_RESIDENTIAL_TYPE)}$", text, re.M
        ):
            raise RuntimeError(f"Official Teton County permit document did not match {row['number']}")
        matches = re.findall(r"^PROJECT DESCRIPTION:\s*([^\r\n]+)", text, re.M)
        if len(matches) != 1:
            return None
        description = matches[0].strip()
        first_scope = description.split(".", 1)[0]
        if OTHER_SCOPE.search(first_scope):
            return None
        if PRINCIPAL_DWELLING.search(first_scope):
            return first_scope
        if re.fullmatch(r"residential\s*\|\s*new construction", description, re.I):
            structures = [value.strip() for value in row.get("structureDescriptions", [])]
            if any(PRINCIPAL_DWELLING.search(value) and not OTHER_SCOPE.search(value) for value in structures):
                return description
        return None

    def _permit(self, row: dict) -> Permit:
        url = urlsplit(row["sourceUrl"])
        if url.scheme != "https" or url.hostname != self.hostname or not url.path.startswith(
            "/PermittingPublic/PermitLandingPagePublic/Index/"
        ):
            raise RuntimeError("SmartGov permit detail was outside the configured issuer")
        commercial = "commercial new construction" in row["permitType"].lower()
        return Permit(
            state="WY",
            jurisdiction=self.name,
            permit_number=row["number"],
            issued_date=row["issue"],
            permit_type=row["permitType"],
            building_use="Commercial" if commercial else None,
            project_name=row.get("project"),
            address=row.get("address") or "",
            contractor=row.get("contractor"),
            status=row.get("status"),
            source_name=self.name,
            source_url=row["sourceUrl"],
            raw={
                "description": row.get("description"),
                "official_issue_date": row["issue"],
                "list_issue_date": row.get("listIssue"),
                "official_case_type": row["permitType"],
            },
        )


TOWN_OF_JACKSON = SmartGovIssuedCollector(
    "Town of Jackson", "town", "twn-jackson-wy.smartgovcommunity.com", access_hold=True
)
TETON_COUNTY_WY = SmartGovIssuedCollector(
    "Teton County", "county", "co-teton-wy.smartgovcommunity.com", access_hold=True
)


LARAMIE_COUNTY_WY = SmartGovIssuedCollector(
    "Laramie County", "laramie", "co-laramie-wy.smartgovcommunity.com", freshness_days=45, access_hold=True
)
