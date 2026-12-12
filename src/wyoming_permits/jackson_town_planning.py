"""Publish a reviewed selection of Town of Jackson development milestones."""

import csv
from datetime import date, datetime
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


ISSUER = "Town of Jackson"
ARCHIVE = "https://www.jacksonwy.gov/491/Agendas-Minutes"
EXPORT = "jackson-town-planning"
INTAKE = Path(__file__).resolve().parents[2] / "data" / "jackson-town-planning-intake.json"
STAGES = {
    "sketch_approved": "Sketch plan approved",
    "continued": "Town Council continued development-plan review",
    "docketed": "Development plan on Town Council agenda. Outcome unverified.",
}
FIELDS = ("key", "case_key", "project_key", "record_kind", "issuer", "case_id", "event_date", "confirmed_action_date",
          "stage", "project_name", "location", "summary", "official_evidence_url", "official_packet_url",
          "official_document_sha256")


def reviewed_snapshot(path=INTAKE):
    intake = json.loads(path.read_text(encoding="utf-8"))
    reviewed = datetime.fromisoformat(intake["reviewed_at"])
    if intake["issuer"] != ISSUER or reviewed.tzinfo is None:
        raise ValueError("Dated Town of Jackson review required")
    observations = {}
    for case in intake["observations"]:
        case_id, stage = case["case_id"], case["stage"]
        meeting = date.fromisoformat(case["event_date"])
        attachment = urlsplit(case["official_evidence_url"])
        packet = urlsplit(case["official_packet_url"])
        if (
            meeting > reviewed.date() or stage not in STAGES or not re.fullmatch(r"P[0-9]{2}-[0-9]{3}", case_id)
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", case["project_id"])
            or attachment.scheme != "https" or attachment.netloc != "jacksonwy.portal.civicclerk.com"
            or not re.fullmatch(r"/event/[0-9]+/files/attachment/[0-9]+", attachment.path)
            or attachment.query or attachment.fragment
            or packet.scheme != "https" or packet.netloc != "jacksonwy.api.civicclerk.com" or packet.query
            or not re.fullmatch(r"/v1/Meetings/GetMeetingFileStream\(fileId=[0-9]+,plainText=false\)", packet.path)
            or not re.fullmatch(r"page=[1-9][0-9]*", packet.fragment)
            or not re.fullmatch(r"[0-9a-f]{64}", case["official_document_sha256"])
            or any(not case[field].strip() for field in ("project_name", "location", "summary"))
        ):
            raise ValueError(f"Invalid reviewed Town planning case {case_id}")
        case_key = f"WY:TOWN OF JACKSON:PLANNING:{case_id}"
        key = f"{case_key}:{meeting}:{stage}"
        row = {field: case[field] for field in ("case_id", "event_date", "project_name", "location", "summary",
                                               "official_evidence_url", "official_packet_url", "official_document_sha256")}
        row.update(key=key, case_key=case_key, project_key=f"WY:TOWN OF JACKSON:PROJECT:{case['project_id']}",
                   record_kind="planning", issuer=ISSUER, stage=STAGES[stage],
                   confirmed_action_date=meeting.isoformat() if stage != "docketed" else None)
        if key in observations and observations[key] != row:
            raise ValueError(f"Conflicting Town planning observation {key}")
        observations[key] = row
    if not observations:
        raise ValueError("No reviewed Town planning observations")
    rows = sorted(observations.values(), key=lambda record: (record["event_date"], record["key"]), reverse=True)
    return {
        "schema_version": 1, "issuer": ISSUER, "record_kind": "planning", "source_url": ARCHIVE,
        "reviewed_at": reviewed.isoformat(),
        "scope": "Selected Town case attachments and minutes published with the December 7, 2026 Council packet.",
        "source_health": {
            "status": "manual", "case_count": len({r["case_key"] for r in rows}),
            "project_count": len({r["project_key"] for r in rows}), "observation_count": len(rows),
            "latest_reviewed_meeting_date": max(r["event_date"] for r in rows),
            "latest_official_record_date": max((r["confirmed_action_date"] for r in rows if r["confirmed_action_date"]), default=None),
        },
        "observations": rows,
    }


def write_planning(public_data, snapshot, *, export=EXPORT, fields=FIELDS, authority="Town", packet_label="Council packet page"):
    public_data.mkdir(parents=True, exist_ok=True)
    (public_data / f"{export}.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (public_data / f"{export}.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(snapshot["observations"])
    columns = (("case_id", "Case"), ("event_date", "Date"), ("stage", "Planning milestone"),
               ("project_name", "Project"), ("location", "Location"), ("summary", "Scope"))
    rows = []
    for row in snapshot["observations"]:
        cells = "".join(f'<td data-label="{label}">{escape(str(row[field]))}</td>' for field, label in columns)
        rows.append(
            f'<tr>{cells}<td><a href="{escape(row["official_evidence_url"])}">Official {escape(authority)} attachment</a> · '
            f'<a href="{escape(row["official_packet_url"])}">{escape(packet_label)}</a></td></tr>'
        )
    headers = "".join(f"<th>{label}</th>" for _, label in columns)
    latest = snapshot["source_health"]["latest_official_record_date"] or "None verified"
    scope = escape(snapshot["scope"])
    reviewed = escape(snapshot["reviewed_at"][:10])
    title = escape(snapshot["issuer"]) + " development planning"
    html = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title}</title>'
        '<style>body{max-width:74rem;margin:1rem auto;padding:0 1rem;font:1rem/1.5 system-ui;color-scheme:light dark}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}th,td{text-align:left;padding:.5rem;border-bottom:1px solid GrayText}'
        '@media(max-width:52rem){table,tbody,tr,td{display:block}'
        'thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}'
        'td{border:0;padding:.16rem 0}td[data-label]::before{content:attr(data-label) " · ";font-weight:bold}'
        'tr{border-top:1px solid GrayText;padding:.5rem 0}}</style>'
        f'<h1>{title}</h1>'
        f'<p>Manually reviewed {reviewed}. Latest confirmed planning action {escape(latest)}. {scope}</p>'
        f'<p><a href="{export}.csv">CSV</a> · <a href="{export}.json">JSON and source health</a> · '
        f'<a href="{escape(snapshot["source_url"])}">{escape(authority)} meeting archive</a></p>'
        f'<table><thead><tr>{headers}<th>Evidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>\n'
    )
    (public_data / f"{export}.csv.html").write_text(html, encoding="utf-8")
