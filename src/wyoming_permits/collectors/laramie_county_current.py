from __future__ import annotations

import html
import re
from datetime import date
from subprocess import TimeoutExpired
from urllib.parse import urljoin

import requests

from .base import CollectionResult, SourceAccessHold
from .laramie_county import LaramieCountyCollector
from .smartgov_issued import LARAMIE_COUNTY_WY
from ..models import Permit


SMARTGOV_SOURCE_NAME = "Laramie County SmartGov"


# Jina/read-only renderers may preserve a site's relative href instead of
# normalizing it to an absolute URL. Accept both forms and resolve them against
# the official Laramie County landing page before returning a source URL.
READER_LINK_RE = re.compile(
    r"\[(?P<label>[^\]]+)\]\((?P<href><[^>]+>|[^)\s]+)(?:\s+['\"][^'\"]*['\"])?\)",
    re.I,
)


def current_year_report_links(
    markdown: str,
    year: int | None = None,
    base_url: str = LaramieCountyCollector.landing_url,
) -> list[str]:
    wanted_year = str(year or date.today().year)
    discovered: set[str] = set()
    for match in READER_LINK_RE.finditer(markdown or ""):
        label = html.unescape(match.group("label"))
        raw_href = html.unescape(match.group("href")).strip("<>")
        href = urljoin(base_url, raw_href)
        hay = f"{label} {href}".lower()
        if (
            wanted_year in hay
            and "building" in hay
            and "permit" in hay
            and "valuation" in hay
            and ".pdf" in href.lower()
            and "laramiecountywy.gov" in href.lower()
        ):
            discovered.add(href)
    return sorted(discovered)


class LaramieCountyCurrentCollector(LaramieCountyCollector):
    """Discover all current-year official Laramie County permit reports.

    The county consistently identifies the year in the human-readable link
    label, while some PDF filenames omit the year and some renderers preserve
    relative hrefs. The base collector remains responsible for source identity
    validation and permit parsing.
    """

    def __init__(self, *, monthly_access_hold: bool = False):
        self.monthly_access_hold = monthly_access_hold

    def collect(self, session: requests.Session | None = None) -> CollectionResult:
        if self.monthly_access_hold and LARAMIE_COUNTY_WY.access_hold:
            raise SourceAccessHold(
                "Automated SmartGov collection paused under the publisher's crawler policy. "
                "County monthly reports are paused while direct access is denied."
            )
        permits: dict[str, Permit] = {}
        notes: list[str] = []
        failures: list[str] = []
        source_url = self.source_url
        sources = [("County SmartGov", LARAMIE_COUNTY_WY.collect)]
        if self.monthly_access_hold:
            failures.append("County monthly reports are paused while direct access is denied.")
        else:
            sources.insert(0, ("County monthly reports", super().collect))
        for name, collect in sources:
            try:
                result = collect(session)
            except SourceAccessHold as exc:
                failures.append(f"{name}: {exc}")
                continue
            except (OSError, RuntimeError, ValueError, requests.RequestException, TimeoutExpired) as exc:
                failures.append(f"{name} refresh failed: {exc}")
                continue
            if name == "County SmartGov":
                source_url = result.source_url
                usable = [
                    permit for permit in result.permits
                    if permit.address.split(",", 1)[0].strip().upper() not in {"", "UNKNOWN", "TBD"}
                ]
                missing = len(result.permits) - len(usable)
                if missing:
                    notes.append(f"County SmartGov withheld {missing} without a verified jobsite.")
                result.permits = usable
                for permit in result.permits:
                    permit.source_name = SMARTGOV_SOURCE_NAME
            for permit in result.permits:
                permits.setdefault(permit.key, permit)
            notes.append(result.note)

        if len(failures) == 2:
            raise RuntimeError(" ".join(failures))
        notes.extend(failures)
        notes.append("Laramie County issues these permits separately from the City of Cheyenne and the City of Laramie.")
        return CollectionResult(self.name, list(permits.values()), source_url, " ".join(notes), partial=bool(failures))


    def discover_report_urls(self, session: requests.Session) -> list[str]:
        discovered = set(super().discover_report_urls(session))
        try:
            response = session.get(
                self.reader_prefix + self.landing_url,
                headers={"Accept": "text/plain"},
                timeout=90,
            )
            if response.ok:
                discovered.update(
                    current_year_report_links(
                        response.text,
                        base_url=self.landing_url,
                    )
                )
        except requests.RequestException:
            pass
        return sorted(discovered)
