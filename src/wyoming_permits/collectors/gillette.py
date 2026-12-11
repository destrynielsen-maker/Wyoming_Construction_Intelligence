"""Issued principal building permits from the City of Gillette's EnerGov layers."""

from datetime import datetime, time, timedelta
from math import isfinite
import re
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .base import CollectionResult, new_session
from ..classify import MULTI, SINGLE
from ..models import Permit


_OID = "ObjectID"
_NUMBER = "PMPERMIT_NUMBER"
_ISSUED = "ISSUEDATE"
_TYPE = "PMPERMITTYPE_NAME"
_WORK = "PMPERMITWORKCLASS_NAME"
_STATUS = "PMPERMITSTATUS_NAME"
_FIELDS = (_OID, _NUMBER, _ISSUED, _TYPE, _WORK, _STATUS, "ADDRESS", "COST")
_SCOPE = {_TYPE: "BI Building Residential", _WORK: "New Single Family Detached", _STATUS: "Issued"}
_ID = re.compile(r"BPR[0-9]{4}-[0-9]+", re.ASCII)
_COMMERCIAL_ID = re.compile(r"BPC[0-9]{4}-[0-9]+", re.ASCII)
_NEW_SCOPE = re.compile(r"\b(?:new|build|construct(?:ion|ing)?)\b", re.I)
_PRINCIPAL_USE = re.compile(
    r"\b(?:steel building|metal building|commercial building|industrial building|office|restaurant|warehouse|shop|"
    r"store|hotel|school|clinic|hospital|retail building|new building)\b", re.I
)
_NON_PRINCIPAL = re.compile(
    r"\b(?:foundation[- ]only|continuation|continouation|playground|play equipment|network cabinet|utility cabinet|"
    r"park equipment|tenant improvement|addition|alteration|remodel|replace|replacing|replacement|demolition)\b", re.I
)


class GilletteCollector:
    name = "Gillette"
    jurisdiction = "Gillette"
    freshness_days = 14
    lookback_days = 90
    page_size = 200
    fields = _FIELDS
    scope = _SCOPE
    permit_id = _ID
    scope_name = "detached-home"
    source_name = "City of Gillette Residential New Buildings EnerGov"
    building_use = "Single family detached"
    units = 1
    source_url = (
        "https://gisportal.gillettewy.gov/arcgisserver/rest/services/"
        "PLDevelopmentSummaryResidentialEnerGovMS/MapServer/0"
    )

    def _query(self, session, **params):
        response = session.get(f"{self.source_url}/query", params={"f": "json", **params}, timeout=(8, 25))
        response.raise_for_status()
        result = response.json()
        if "error" in result:
            raise RuntimeError(f"Gillette ArcGIS query failed: {result['error'].get('message')}")
        return result

    def _object_ids(self, session, where):
        result = self._query(session, where=where, returnIdsOnly="true")
        ids = result.get("objectIds")
        if (result.get("objectIdFieldName") != _OID or not isinstance(ids, list)
                or result.get("exceededTransferLimit") or any(type(value) is not int for value in ids)
                or len(set(ids)) != len(ids)):
            raise RuntimeError("Gillette ArcGIS returned invalid or duplicate object identifiers")
        return sorted(ids)

    def _permit(self, row, start, end, zone):
        if any(row.get(field) != label for field, label in self.scope.items()):
            raise RuntimeError(f"Gillette ArcGIS returned a record outside the verified {self.scope_name} scope")
        number = (row[_NUMBER] or "").strip()
        if not self.permit_id.fullmatch(number):
            raise RuntimeError(f"Gillette ArcGIS returned an invalid {self.scope_name} permit number")
        stamp = row[_ISSUED]
        if type(stamp) is not int:
            raise RuntimeError("Gillette permit lacks an official issue date")
        issued = datetime.fromtimestamp(stamp / 1000, tz=zone)
        if issued.time() != time() or not start <= issued.date() <= end:
            raise RuntimeError("Gillette issue-date encoding or collection window changed")
        address = (row["ADDRESS"] or "").strip()
        if not address:
            raise RuntimeError(f"Gillette ArcGIS returned a {self.scope_name} permit without a site address")
        valuation = row["COST"]
        if valuation is not None and (type(valuation) not in (int, float) or not isfinite(valuation)):
            raise RuntimeError("Gillette ArcGIS returned an invalid valuation")
        evidence = urlencode({"f": "pjson", "where": f"{_NUMBER} = '{number}'",
                              "outFields": f"{','.join(_FIELDS)},DESCRIPTION", "returnGeometry": "false"})
        return Permit(
            state="WY", jurisdiction=self.jurisdiction, permit_number=number, issued_date=issued.date().isoformat(),
            permit_type=self.scope[_WORK].strip(), building_use=self.building_use, address=address,
            units=self.units, valuation=valuation, status=row[_STATUS],
            source_name=self.source_name,
            source_url=f"{self.source_url}/query?{evidence}",
            raw={"official_permit_type": row[_TYPE], "official_work_class": row[_WORK]},
        )

    def _eligible(self, row):
        return True

    def _note(self, start, end, observed, permits, ids):
        return (f"City of Gillette detached single-family homes with Issued status and an official Mountain civil "
                f"issue date from {start} through {end}. {len(permits)} permits reconciled to {len(ids)} city GIS records. "
                "Manufactured homes, additions, commercial permits and Campbell County permits are outside the scope.")

    def collect(self, session=None, today=None, start=None):
        if session is None:
            with new_session() as public_session:
                return self.collect(public_session, today, start)
        zone = ZoneInfo("America/Denver")
        end = today or datetime.now(zone).date()
        window_start = end - timedelta(days=self.lookback_days - 1)
        start = start or window_start
        if not window_start <= start <= end:
            raise ValueError("Gillette issue-date window must be within the supported 90-day lookback")
        stop = end + timedelta(days=1)
        scope = " AND ".join(f"{field} = '{label}'" for field, label in self.scope.items())
        where = (
            f"{scope} AND {_ISSUED} >= TIMESTAMP '{start} 00:00:00'"
            f" AND {_ISSUED} < TIMESTAMP '{stop} 00:00:00'"
        )
        ids = self._object_ids(session, where)
        observed = {}
        for offset in range(0, len(ids), self.page_size):
            page = ids[offset:offset + self.page_size]
            result = self._query(
                session, where=where, objectIds=",".join(map(str, page)),
                outFields=",".join(self.fields), returnGeometry="false",
            )
            rows = [feature["attributes"] for feature in result["features"]]
            if sorted(row[_OID] for row in rows) != page or result.get("exceededTransferLimit"):
                raise RuntimeError("Gillette ArcGIS records did not reconcile to the requested object identifiers")
            for row in rows:
                permit = self._permit(row, start, end, zone)
                accepted = self._eligible(row)
                previous = observed.get(permit.key)
                if previous is not None and previous != (permit, accepted):
                    raise RuntimeError(f"Gillette official rows disagree for permit {permit.permit_number}")
                observed[permit.key] = (permit, accepted)
        if self._object_ids(session, where) != ids:
            raise RuntimeError("Gillette ArcGIS object identifiers changed during collection")
        permits = [permit for permit, accepted in observed.values() if accepted]
        return CollectionResult(
            self.name,
            sorted(permits, key=lambda permit: (permit.issued_date, permit.permit_number), reverse=True),
            self.source_url,
            self._note(start, end, observed, permits, ids),
        )


class GilletteCommercialCollector(GilletteCollector):
    name = "Gillette commercial"
    freshness_days = 30
    fields = (*_FIELDS, "DESCRIPTION")
    scope = {_TYPE: "BI Building Commercial", _WORK: "New Building ", _STATUS: "Issued"}
    permit_id = _COMMERCIAL_ID
    scope_name = "commercial new-building"
    source_name = "City of Gillette Commercial New Buildings EnerGov"
    building_use = "Commercial"
    units = None
    source_url = (
        "https://gisportal.gillettewy.gov/arcgisserver/rest/services/"
        "PLDevelopmentSummaryCommercialEnerGovMS/MapServer/0"
    )

    def _eligible(self, row):
        if "DESCRIPTION" not in row or (row["DESCRIPTION"] is not None and not isinstance(row["DESCRIPTION"], str)):
            raise RuntimeError("Gillette commercial scope description field changed")
        description = row["DESCRIPTION"] or ""
        return bool(_NEW_SCOPE.search(description) and _PRINCIPAL_USE.search(description) and
                    not any(pattern.search(description) for pattern in (_NON_PRINCIPAL, MULTI, SINGLE)))

    def _note(self, start, end, observed, permits, ids):
        latest_official = max((permit.issued_date for permit, _ in observed.values()), default="none in window")
        return (f"City of Gillette commercial new-building issue window {start} through {end}. "
                f"Reconciled {len(ids)} official GIS rows and {len(observed)} distinct permits, with {len(permits)} "
                f"verified principal buildings. Latest official issue in this source window: {latest_official}. "
                "Trade work, residential uses, site and partial foundation permits, and unclear scopes are excluded.")
