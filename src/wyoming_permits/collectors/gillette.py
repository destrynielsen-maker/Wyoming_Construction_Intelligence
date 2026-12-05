"""Issued detached home permits from the City of Gillette's published EnerGov layer."""

from datetime import datetime, time, timedelta
from math import isfinite
import re
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .base import CollectionResult, new_session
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


class GilletteCollector:
    name = "Gillette"
    freshness_days = 14
    lookback_days = 90
    page_size = 200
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
                or any(type(value) is not int for value in ids) or len(set(ids)) != len(ids)):
            raise RuntimeError("Gillette ArcGIS returned invalid or duplicate object identifiers")
        return sorted(ids)

    def _permit(self, row, start, end, zone):
        if any(row.get(field) != label for field, label in _SCOPE.items()):
            raise RuntimeError("Gillette ArcGIS returned a record outside the verified detached-home scope")
        number = (row[_NUMBER] or "").strip()
        if not _ID.fullmatch(number):
            raise RuntimeError("Gillette ArcGIS returned an invalid detached-home permit number")
        stamp = row[_ISSUED]
        if type(stamp) is not int:
            raise RuntimeError("Gillette permit lacks an official issue date")
        issued = datetime.fromtimestamp(stamp / 1000, tz=zone)
        if issued.time() != time() or not start <= issued.date() <= end:
            raise RuntimeError("Gillette issue-date encoding or collection window changed")
        address = (row["ADDRESS"] or "").strip()
        if not address:
            raise RuntimeError("Gillette ArcGIS returned a detached-home permit without a site address")
        valuation = row["COST"]
        if valuation is not None and (type(valuation) not in (int, float) or not isfinite(valuation)):
            raise RuntimeError("Gillette ArcGIS returned an invalid valuation")
        evidence = urlencode({"f": "pjson", "where": f"{_NUMBER} = '{number}'",
                              "outFields": f"{','.join(_FIELDS)},DESCRIPTION", "returnGeometry": "false"})
        return Permit(
            state="WY", jurisdiction=self.name, permit_number=number, issued_date=issued.date().isoformat(),
            permit_type=_SCOPE[_WORK], building_use="Single family detached", address=address,
            units=1, valuation=valuation, status=row[_STATUS],
            source_name="City of Gillette Residential New Buildings EnerGov",
            source_url=f"{self.source_url}/query?{evidence}",
            raw={"official_permit_type": row[_TYPE], "official_work_class": row[_WORK]},
        )

    def collect(self, session=None, today=None):
        if session is None:
            with new_session() as public_session:
                return self.collect(public_session, today)
        zone = ZoneInfo("America/Denver")
        end = today or datetime.now(zone).date()
        start = end - timedelta(days=self.lookback_days - 1)
        stop = end + timedelta(days=1)
        scope = " AND ".join(f"{field} = '{label}'" for field, label in _SCOPE.items())
        where = (
            f"{scope} AND {_ISSUED} >= TIMESTAMP '{start} 00:00:00'"
            f" AND {_ISSUED} < TIMESTAMP '{stop} 00:00:00'"
        )
        ids = self._object_ids(session, where)
        permits = {}
        for offset in range(0, len(ids), self.page_size):
            page = ids[offset:offset + self.page_size]
            result = self._query(
                session, where=where, objectIds=",".join(map(str, page)),
                outFields=",".join(_FIELDS), returnGeometry="false",
            )
            rows = [feature["attributes"] for feature in result["features"]]
            if sorted(row[_OID] for row in rows) != page or result.get("exceededTransferLimit"):
                raise RuntimeError("Gillette ArcGIS records did not reconcile to the requested object identifiers")
            for row in rows:
                permit = self._permit(row, start, end, zone)
                previous = permits.get(permit.key)
                if previous is not None and previous != permit:
                    raise RuntimeError(f"Gillette official rows disagree for permit {permit.permit_number}")
                permits[permit.key] = permit
        if self._object_ids(session, where) != ids:
            raise RuntimeError("Gillette ArcGIS object identifiers changed during collection")
        return CollectionResult(
            self.name,
            sorted(permits.values(), key=lambda permit: (permit.issued_date, permit.permit_number), reverse=True),
            self.source_url,
            f"City of Gillette detached single-family homes with Issued status and an official Mountain civil "
            f"issue date from {start} through {end}. {len(permits)} permits reconciled to {len(ids)} city GIS records. "
            "Manufactured homes, additions, commercial permits and Campbell County permits are outside the scope.",
        )
