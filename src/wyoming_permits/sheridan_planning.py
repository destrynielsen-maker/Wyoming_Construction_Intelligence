"""Publish reviewed City of Sheridan planning decisions and agenda observations."""

from datetime import date, datetime
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .jackson_town_planning import FIELDS, write_planning


ISSUER = "City of Sheridan"
COUNTY = "Sheridan County"
ARCHIVE = "https://www.sheridanwy.gov/government/clerk_s_office/agendas_and_minutes"
EXPORT = "sheridan-city-planning"
INTAKE = Path(__file__).resolve().parents[2] / "data" / f"{EXPORT}-intake.json"
STAGES = {
    "council_first_reading_docketed": "First Council reading listed on the agenda. Outcome unverified.",
    "commission_recommended": "Planning Commission recommended approval",
    "council_final_plat_approved": "City Council approved the final plat",
}
SCOPE_FIELDS = ("entry_count", "entry_count_kind", "sewer_capacity_equivalent_units")
CSV_FIELDS = (*FIELDS[:5], "county", *FIELDS[5:], *SCOPE_FIELDS)


def _official_pdf(value):
    url = urlsplit(value)
    return (
        url.scheme == "https" and url.netloc == "public.destinyhosted.com" and not url.query
        and re.fullmatch(r"/sheridocs/20[0-9]{2}/(?:CC|PLAN)/[0-9]{8}_[0-9]+/[^/]+\.pdf", url.path)
        and re.fullmatch(r"page=[1-9][0-9]*", url.fragment)
    )


def reviewed_snapshot(path=INTAKE):
    intake = json.loads(path.read_text(encoding="utf-8"))
    reviewed = datetime.fromisoformat(intake["reviewed_at"])
    start, end = (date.fromisoformat(intake["reviewed_period"][field]) for field in ("start", "end"))
    commission = date.fromisoformat(intake["next_regular_commission_date"])
    council = date.fromisoformat(intake["next_regular_council_date"])
    if (intake["issuer"] != ISSUER or reviewed.tzinfo is None
            or not start <= end <= reviewed.date() < commission <= council):
        raise ValueError("An explicitly dated City of Sheridan review is required")
    observations = {}
    for case in intake["observations"]:
        case_id, stage = case["case_id"], case["stage"]
        meeting = date.fromisoformat(case["event_date"])
        quantity_kind, capacity = case["entry_count_kind"], case["sewer_capacity_equivalent_units"]
        if (
            not start <= meeting <= end or stage not in STAGES or not re.fullmatch(r"PL-[0-9]{2}-[0-9]{2,}", case_id)
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", case["project_id"])
            or not _official_pdf(case["official_evidence_url"]) or not _official_pdf(case["official_packet_url"])
            or not re.fullmatch(r"[0-9a-f]{64}", case["official_document_sha256"])
            or any(not case[field].strip() for field in ("project_name", "location", "summary"))
            or type(case["entry_count"]) is not int or case["entry_count"] < 1
            or quantity_kind not in {"contemplated_phase_units", "final_plat_lots"}
            or (quantity_kind == "contemplated_phase_units" and (type(capacity) is not int or capacity < 1))
            or (quantity_kind == "final_plat_lots" and capacity is not None)
        ):
            raise ValueError(f"Invalid reviewed City planning case {case_id}")
        case_key = f"WY:CITY OF SHERIDAN:PLANNING:{case_id}"
        key = f"{case_key}:{meeting}:{stage}"
        row = {field: case[field] for field in ("case_id", "event_date", "project_name", "location", "summary",
                                               "official_evidence_url", "official_packet_url",
                                               "official_document_sha256", *SCOPE_FIELDS)}
        row.update(key=key, case_key=case_key, project_key=f"WY:CITY OF SHERIDAN:PROJECT:{case['project_id']}",
                   record_kind="planning", issuer=ISSUER, county=COUNTY, stage=STAGES[stage],
                   confirmed_action_date=None if stage == "council_first_reading_docketed" else meeting.isoformat())
        if key in observations and observations[key] != row:
            raise ValueError(f"Conflicting City planning observation {key}")
        observations[key] = row
    if not observations:
        raise ValueError("No reviewed City of Sheridan planning observations")
    rows = sorted(observations.values(), key=lambda row: (row["event_date"], row["key"]), reverse=True)
    return {
        "schema_version": 1, "issuer": ISSUER, "county": COUNTY, "record_kind": "planning", "source_url": ARCHIVE,
        "reviewed_at": reviewed.isoformat(),
        "scope": (f"Selected City Planning Commission and Council records from {start} through {end}. "
                  f"Next regular Commission meeting {commission}. Next regular Council meeting {council}. "
                  "Coverage is limited to the reviewed zoning and subdivision milestones."),
        "source_health": {
            "status": "manual", "case_count": len({r["case_key"] for r in rows}),
            "project_count": len({r["project_key"] for r in rows}), "observation_count": len(rows),
            "coverage_start": start.isoformat(), "coverage_end": end.isoformat(),
            "latest_reviewed_meeting_date": max(r["event_date"] for r in rows),
            "latest_official_record_date": max((r["confirmed_action_date"] for r in rows if r["confirmed_action_date"]), default=None),
            "next_regular_commission_date": commission.isoformat(), "next_regular_council_date": council.isoformat(),
        },
        "observations": rows,
    }


def write_sheridan_planning(public_data, snapshot):
    write_planning(public_data, snapshot, export=EXPORT, fields=CSV_FIELDS, authority="City", packet_label="Meeting packet page")
