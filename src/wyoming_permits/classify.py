from __future__ import annotations
import re
from .models import Permit

EXCLUDE = re.compile(
    r"\b(re-?roof|roofing|mechanical|plumbing|electrical|solar|photovoltaic|"
    r"sign|fence|pool|spa|demolition|demo\b|water heater|tenant improvement|"
    r"tenant finish|addition|alteration|remodel|repair|deck|patio cover|revision|"
    r"replacement|replace|re-side|siding)\b",
    re.I,
)
MULTI = re.compile(
    r"\b(multi[ -]?family|apartment|apartments|townhome|townhomes|townhouse|"
    r"duplex|triplex|fourplex|condo|minium|\d+\s*[- ]?unit|\d+\s*[- ]?plex)\b",
    re.I,
)
SINGLE = re.compile(
    r"\b(single[- ]family|single family residence|single family dwelling|"
    r"new residence|new residential|new home|new dwelling|sfr|detached dwelling)\b",
    re.I,
)
COMMERCIAL_USE = re.compile(
    r"\b(commercial|warehouse|industrial|office|retail|restaurant|hotel|motel|"
    r"school|hospital|medical|clinic|storage|shop|business|mercantile|institutional)\b",
    re.I,
)
NEW_HINT = re.compile(r"\b(new|ground[- ]up|construct|construction|shell|building)\b", re.I)
TOWN_RESIDENTIAL_NEW_TYPES = {
    "B-Residential New Construction",
    "B-Residential new construction under 3001 sf",
}

def infer_units(text: str) -> int | None:
    values = []
    for pattern in (r"\b(\d+)\s*[- ]?unit\b", r"\b(\d+)\s*[- ]?plex\b"):
        values.extend(int(x) for x in re.findall(pattern, text, flags=re.I))
    return max(values) if values else None

def _casper_whole_home(p: Permit) -> bool:
    """Trade names in the scope of a complete home are not separate trade permits."""
    raw = p.raw or {}
    if not (
        p.state == "WY" and p.jurisdiction == "Casper" and p.status == "Issued"
        and p.source_name == "City of Casper Building Division"
        and p.permit_type == raw.get("official_permit_type") == "Building Residential - New Home Construction Permit"
        and raw.get("official_work_class") == "New Construction"
        and re.fullmatch(r"BLDR-\d{6}-\d{4}", p.permit_number)
        # Only promote after the City has returned a verified location in a fresh pull.
        and raw.get("official_address_type") == "Location" and p.address and p.address.strip()
        and p.issued_date and str(raw.get("official_issue_timestamp") or "").split("T")[0] == p.issued_date
    ):
        return False
    scope = " ".join((p.project_name or "").lower().split())
    if not re.match(r"^construction of a new single[- ]family (?:residential dwelling|residence)\b", scope):
        return False
    if not all(phrase in scope for phrase in ("foundation", "structural framing", "interior finishes")):
        return False
    if MULTI.search(scope) or re.search(
        r"\b(?:only|limited|excluding|exclude|except|partial|portion|permit for|by others|separate permit|"
        r"accessory|adu|as[- ]built|future|proposed|cancelled|void|deferred|not included)\b", scope
    ):
        return False
    return all(m[0].lower() in {"roofing", "electrical", "mechanical", "plumbing"} for m in EXCLUDE.finditer(scope))


def classify_permit(p: Permit) -> Permit:
    raw = p.raw or {}
    desc = str(raw.get("description") or raw.get("DESCRIPTION") or "")
    text = " ".join([
        p.permit_type or "", p.building_use or "", p.project_name or "", desc,
        str(raw.get("prefix") or ""), str(raw.get("district") or ""),
    ])
    if p.units is None:
        p.units = infer_units(text)
    excluded = bool(EXCLUDE.search(text))
    if excluded and _casper_whole_home(p) and not EXCLUDE.search(desc):
        excluded = False
    if MULTI.search(text) and not excluded:
        p.classification = "MULTIFAMILY"; p.qualifies = True; p.new_construction_confidence = "HIGH" if NEW_HINT.search(text) else "MEDIUM"
    elif SINGLE.search(text) and not excluded:
        p.classification = "SINGLE_FAMILY"; p.qualifies = True; p.new_construction_confidence = "HIGH"
    elif COMMERCIAL_USE.search(text) and NEW_HINT.search(text) and not excluded:
        p.classification = "COMMERCIAL"; p.qualifies = True; p.new_construction_confidence = "HIGH"
    elif (
        p.state == "WY"
        and p.jurisdiction == "Town of Jackson"
        and raw.get("official_case_type") in TOWN_RESIDENTIAL_NEW_TYPES
        and not excluded
    ):
        p.classification = "RESIDENTIAL"
        p.qualifies = True
        p.new_construction_confidence = "HIGH"
    else:
        p.classification = "OTHER"; p.qualifies = False; p.new_construction_confidence = "LOW"
    if not p.qualifies:
        p.score = 0; return p
    score = {"MULTIFAMILY": 40, "COMMERCIAL": 30, "SINGLE_FAMILY": 15, "RESIDENTIAL": 0}[p.classification]
    value = float(p.valuation or 0)
    if value >= 10_000_000: score += 20
    elif value >= 5_000_000: score += 15
    elif value >= 1_000_000: score += 10
    elif value >= 500_000: score += 5
    units = int(p.units or 0)
    if units >= 100: score += 20
    elif units >= 50: score += 15
    elif units >= 20: score += 10
    elif units >= 5: score += 5
    sqft = 0
    try: sqft = float(raw.get("sqft") or raw.get("SqFt") or 0)
    except (TypeError, ValueError): pass
    if sqft >= 100_000: score += 10
    elif sqft >= 25_000: score += 5
    if p.contractor: score += 5
    if p.owner: score += 3
    p.score = min(score, 100)
    return p
