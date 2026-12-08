"""Issued principal building permits from the City of Cody's public Cityworks map."""

from datetime import datetime, time, timedelta, timezone
import re
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .base import CollectionResult, new_session
from ..models import Permit


_ZONE = ZoneInfo("America/Denver")
_OBJECT_ID = "CaObjectId"
_FIELDS = (
    _OBJECT_ID, "CaseNumber", "CaseName", "CaseType", "CaseTypeDesc",
    "DateIssued", "Location", "ProjectCode", "ProjectDesc",
)
_PRINCIPAL_WORK = {
    ("B-RNEW", "01NSFDWELL"): ("New single-family dwelling", "Single family detached", 1),
    ("B-CNEW", "09NEWCOMMERCIAL"): ("New commercial building", "Commercial", None),
}
_NUMBER = re.compile(r"BLD[0-9]{4}-[0-9]+", re.ASCII)
_EXISTING_SCOPE = re.compile(r"\b(existing|interior completion|tenant|remodel|repair|alteration|revision)\b", re.I)


def _midnight_utc(day):
    return datetime.combine(day, time.min, _ZONE).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class CodyCollector:
    name = "Cody"
    freshness_days = 30
    lookback_days = 90
    page_size = 50
    source_url = "https://www.arcgis.com/apps/mapviewer/index.html?webmap=ca9f761284874fec883e3fa5f470f04c"
    layer_directory = (
        "https://app06.cityworksonline.com/CLIENT_CodyWY/gis/1/1/rest/services/qe/FeatureServer"
    )

    def _request(self, session, url, **params):
        response = session.get(url, params={"f": "json", **params}, timeout=(8, 25))
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            raise RuntimeError(f"Cody Cityworks query failed: {payload['error'].get('message')}")
        return payload

    def _layer_ids(self, session, start, end):
        expected = {f"Building Permits {year}" for year in range(start.year, end.year + 1)}
        layers = self._request(session, self.layer_directory)["layers"]
        matching = [layer for layer in layers if layer["name"] in expected]
        ids = {layer["id"] for layer in matching}
        if len(matching) != len(expected) or len(ids) != len(expected) or {layer["name"] for layer in matching} != expected:
            raise RuntimeError("Cody Cityworks did not expose one matching issuance layer for each searched year")
        return sorted(ids)

    def _identities(self, session, query, where):
        result = self._request(session, query, where=where, returnIdsOnly="true")
        ids = result.get("objectIds")
        if (result.get("objectIdFieldName") != _OBJECT_ID or not isinstance(ids, list)
                or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids)):
            raise RuntimeError("Cody Cityworks returned invalid or duplicate object IDs")
        return sorted(ids)

    def _rows(self, session, query, where):
        ids = self._identities(session, query, where)
        count = self._request(session, query, where=where, returnCountOnly="true").get("count")
        if type(count) is not int or count != len(ids):
            raise RuntimeError("Cody Cityworks reported a count that differs from its object IDs")
        rows = []
        for offset in range(0, len(ids), self.page_size):
            requested = ids[offset:offset + self.page_size]
            payload = self._request(
                session, query, where=where, objectIds=",".join(map(str, requested)),
                outFields=",".join(_FIELDS), returnGeometry="false",
            )
            batch = [feature["attributes"] for feature in payload["features"]]
            if sorted(row[_OBJECT_ID] for row in batch) != requested or payload.get("exceededTransferLimit"):
                raise RuntimeError("Cody Cityworks page did not reconcile to the requested object IDs")
            rows.extend(batch)
        if self._identities(session, query, where) != ids:
            raise RuntimeError("Cody Cityworks object IDs changed during collection")
        return rows

    def _permit(self, row, query, number, issued):
        category = ((row.get("CaseType") or "").strip(), (row.get("ProjectCode") or "").strip())
        scope = _PRINCIPAL_WORK.get(category)
        description = (row.get("CaseName") or "").strip()
        if not scope or not description or _EXISTING_SCOPE.search(description):
            return None
        if not _NUMBER.fullmatch(number):
            raise RuntimeError("Cody Cityworks returned a principal permit with an invalid permit number")
        address = (row.get("Location") or "").strip()
        if not address:
            raise RuntimeError(f"Cody permit {number} lacks an official jobsite address")
        permit_type, use, units = scope
        evidence = urlencode({
            "where": f"CaseNumber = '{number}'", "returnGeometry": "false",
            "outFields": ",".join(_FIELDS), "f": "pjson",
        })
        return Permit(
            state="WY", jurisdiction=self.name, permit_number=number, issued_date=issued.isoformat(),
            permit_type=permit_type, building_use=use, units=units, project_name=description,
            address=address, status="Issued", source_name="City of Cody Cityworks public map",
            source_url=f"{query}?{evidence}",
            raw={"official_application_type": row["CaseTypeDesc"],
                 "official_project_code": category[1], "official_project_category": row["ProjectDesc"]},
        )

    def collect(self, session=None, today=None, *, start=None):
        if session is None:
            with new_session() as session:
                return self.collect(session, today, start=start)
        end = today or datetime.now(_ZONE).date()
        start = start or end - timedelta(days=self.lookback_days - 1)
        if start > end:
            raise ValueError("Cody issuance window starts after it ends")
        stop = end + timedelta(days=1)
        where = (f"DateIssued >= TIMESTAMP '{_midnight_utc(start)}'"
                 f" AND DateIssued < TIMESTAMP '{_midnight_utc(stop)}'")
        seen = {}
        permits = {}
        for layer_id in self._layer_ids(session, start, end):
            query = f"{self.layer_directory}/{layer_id}/query"
            for row in self._rows(session, query, where):
                number = (row.get("CaseNumber") or "").strip()
                stamp = row.get("DateIssued")
                if not number or type(stamp) is not int:
                    raise RuntimeError("Cody Cityworks issued row lacks its case number or official issue date")
                issue_date = datetime.fromtimestamp(stamp / 1000, _ZONE).date()
                if not start <= issue_date <= end:
                    raise RuntimeError("Cody Cityworks returned an issue date outside the searched window")
                fields = tuple(row[field] for field in _FIELDS if field != _OBJECT_ID)
                if number in seen:
                    if seen[number] != fields:
                        raise RuntimeError(f"Cody Cityworks returned conflicting rows for {number}")
                    continue
                seen[number] = fields
                permit = self._permit(row, query, number, issue_date)
                if permit:
                    permits[permit.key] = permit
        return CollectionResult(
            self.name, sorted(permits.values(), key=lambda permit: (permit.issued_date, permit.permit_number), reverse=True),
            self.source_url,
            f"City of Cody issuance dates {start} through {end}. Verified {len(permits)} principal "
            f"detached-home and new commercial permits from {len(seen)} unique issued Cityworks records. "
            "Accessory dwellings, trade work, alterations, scope conflicts, and other issuers are outside this coverage. "
            "The map does not report contractors or valuation.",
        )
