"""Issued building permits from the Town and County's public SmartGov searches."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from .base import CollectionResult
from ..models import Permit


SEARCH_PATH = "/ApplicationPublic/ApplicationSearchAdvanced"
RUNNER = Path(__file__).with_name("smartgov_issued.cjs")


@dataclass(frozen=True)
class SmartGovIssuedCollector:
    name: str
    tenant: str
    hostname: str
    freshness_days: int = 30

    @property
    def source_url(self) -> str:
        return "https://" + self.hostname + SEARCH_PATH

    def collect(self, session=None) -> CollectionResult:
        completed = subprocess.run(
            ["node", str(RUNNER), self.tenant, "Last 90 Days"],
            capture_output=True,
            check=False,
            timeout=210,
            text=True,
            encoding="utf-8",
        )
        if completed.returncode:
            detail = (completed.stderr or "guest browser exited before collecting").strip()
            raise RuntimeError(f"SmartGov guest collection failed for {self.name}: {detail[:300]}")
        payload = json.loads(completed.stdout)
        permits = [self._permit(row) for row in payload["permits"]]
        scopes = payload["scopes"]
        window = scopes[0]
        if len(permits) != sum(scope["count"] for scope in scopes):
            raise RuntimeError("SmartGov issue-date collection did not reconcile to its source counts")
        covered = ", ".join(scope["type"] for scope in scopes)
        note = (
            f"Official SmartGov issued-date window {window['start']} through {window['end']}. "
            f"Exact building case types: {covered}. "
            "Official permit detail issue dates verified. Unrelated permit types are outside this scope."
        )
        return CollectionResult(self.name, permits, self.source_url, note)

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
    "Town of Jackson", "town", "twn-jackson-wy.smartgovcommunity.com"
)
