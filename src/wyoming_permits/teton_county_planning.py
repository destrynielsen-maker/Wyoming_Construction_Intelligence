"""Publish selected written Teton County planning decisions."""

from datetime import date, datetime
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .jackson_town_planning import FIELDS, write_planning


ISSUER = "Teton County"
ARCHIVE = "https://www.tetoncountywy.gov/AgendaCenter/Board-of-County-Commissioners-2"
EXPORT = "teton-county-planning"
INTAKE = Path(__file__).resolve().parents[2] / "data" / f"{EXPORT}-intake.json"
STAGES = {
    "approval_order_adopted": "County Board adopted the development-plan approval order",
    "subdivision_replat_approved": "County Board approved the subdivision replat",
    "development_plan_approved": "County Board action report records development-plan approval",
}


def _official_record_url(value, meeting, document):
    url = urlsplit(value)
    if url.scheme != "https" or url.netloc != "www.tetoncountywy.gov" or url.query:
        return False
    if document == "Action report":
        return not url.fragment and re.fullmatch(r"/m/newsflash/Home/Detail/[0-9]+", url.path)
    meeting_code = meeting.strftime("%m%d%Y")
    return (re.fullmatch(rf"/AgendaCenter/ViewFile/{document}/_{meeting_code}-[0-9]+", url.path)
            and re.fullmatch(r"page=[1-9][0-9]*", url.fragment))


def reviewed_snapshot(path=INTAKE):
    intake = json.loads(path.read_text(encoding="utf-8"))
    reviewed = datetime.fromisoformat(intake["reviewed_at"])
    start, end = (date.fromisoformat(intake["reviewed_period"][field]) for field in ("start", "end"))
    next_edition = date.fromisoformat(intake["next_edition_date"])
    if (intake["issuer"] != ISSUER or reviewed.tzinfo is None
            or not start <= end <= reviewed.date() < next_edition):
        raise ValueError("An explicitly dated Teton County review is required")

    observations = {}
    for case in intake["observations"]:
        case_id, stage = case["case_id"], case["stage"]
        meeting = date.fromisoformat(case["event_date"])
        prefix = "SD" if stage == "subdivision_replat_approved" else "DEV"
        decision = "Action report" if stage == "development_plan_approved" else "Minutes"
        if (
            stage not in STAGES or not start <= meeting <= end
            or not re.fullmatch(rf"{prefix}20[0-9]{{2}}-[0-9]{{4}}", case_id)
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", case["project_id"])
            or not _official_record_url(case["official_evidence_url"], meeting, decision)
            or not _official_record_url(case["official_packet_url"], meeting, "Agenda")
            or not re.fullmatch(r"[0-9a-f]{64}", case["official_document_sha256"])
            or any(not case[field].strip() for field in ("project_name", "location", "summary"))
        ):
            raise ValueError(f"Invalid reviewed County decision {case_id}")
        case_key = f"WY:TETON COUNTY:PLANNING:{case_id}"
        key = f"{case_key}:{meeting}:{stage}"
        row = {field: case[field] for field in ("case_id", "event_date", "project_name", "location", "summary",
                                               "official_evidence_url", "official_packet_url",
                                               "official_document_sha256")}
        row.update(key=key, case_key=case_key, project_key=f"WY:TETON COUNTY:PROJECT:{case['project_id']}",
                   record_kind="planning", issuer=ISSUER, county=ISSUER, stage=STAGES[stage],
                   confirmed_action_date=meeting.isoformat())
        if key in observations and observations[key] != row:
            raise ValueError(f"Conflicting County planning decision {key}")
        observations[key] = row
    if not observations:
        raise ValueError("No reviewed Teton County planning decisions")

    rows = sorted(observations.values(), key=lambda row: (row["event_date"], row["key"]), reverse=True)
    latest = max(row["event_date"] for row in rows)
    return {
        "schema_version": 1, "issuer": ISSUER, "county": ISSUER, "record_kind": "planning", "source_url": ARCHIVE,
        "reviewed_at": reviewed.isoformat(),
        "scope": (f"Selected County Board minutes and action reports from {start} through {end}. "
                  f"Next Board agenda and approved minutes check {next_edition}. "
                  "Building permits and Town of Jackson actions have separate sources."),
        "source_health": {
            "status": "manual", "case_count": len({row["case_key"] for row in rows}),
            "project_count": len({row["project_key"] for row in rows}), "observation_count": len(rows),
            "coverage_start": start.isoformat(), "coverage_end": end.isoformat(),
            "latest_reviewed_meeting_date": latest, "latest_official_record_date": latest,
            "next_edition_date": next_edition.isoformat(),
        },
        "observations": rows,
    }


def write_teton_planning(public_data, snapshot):
    fields = (*FIELDS[:5], "county", *FIELDS[5:])
    write_planning(public_data, snapshot, export=EXPORT, fields=fields, authority="County",
                   packet_label="County meeting agenda")
