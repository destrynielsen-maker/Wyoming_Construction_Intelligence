"""Issue-date coverage from Green River's monthly municipal building reports."""
from calendar import month_name, monthrange
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re
from time import monotonic, sleep
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import pdfplumber
import requests

from .base import CollectionResult
from ..models import Permit


_HOST = "https://www.grwyo.org"
_ARCHIVE = f"{_HOST}/Archive.aspx?AMID=35"
_LINK = re.compile(r"/Archive\.aspx\?ADID=([0-9]+)", re.I)
_MONTH = re.compile(r"([A-Za-z]+) (20[0-9]{2})")
_TITLE = re.compile(r"CITY OF GREEN RIVER - BUILDING PERMIT REPORT - ([A-Z]+ 20[0-9]{2})")
_ID = re.compile(r"20[0-9]{2}-[0-9]{1,6}")
_HEADER = ("Project Number", "Permit Type", "Date Issued", "Description of Work", "Address", "Contractor",
           "Report Code", "Contract Value", "Fee")
_MONEY = re.compile(r"\$[0-9,]+\.[0-9]{2}")
_DETACHED = re.compile(r"single[- ]family (?:dwelling|residence)(?: \(SFR\))?\.?", re.I)
_MONTHS = {name.casefold(): i for i, name in enumerate(month_name) if name}


def _clean(value):
    return " ".join((value or "").split())


def _money(value):
    if not _MONEY.fullmatch(value):
        raise ValueError("Green River report has an invalid currency field")
    return Decimal(value[1:].replace(",", ""))


def _previous_month(day):
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


class GreenRiverCollector:
    name = "Green River"
    source_name = "City of Green River monthly issued building reports"
    source_url = _ARCHIVE
    freshness_days = 60
    crawl_delay = 10
    _next_request = 0

    def _get(self, session, url):
        for attempt in range(2):
            remaining = self._next_request - monotonic()
            if remaining > 0:
                sleep(remaining)
            self._next_request = monotonic() + self.crawl_delay
            try:
                response = session.get(url, timeout=(10, 30), allow_redirects=False)
            except requests.Timeout as exc:
                if attempt:
                    raise RuntimeError(f"Green River timed out twice retrieving {url}") from exc
            else:
                response.raise_for_status()
                return response

    def _editions(self, page, today):
        links = {}
        for anchor in BeautifulSoup(page, "html.parser").find_all("a", href=True):
            address = urljoin(self.source_url, anchor["href"])
            link = _LINK.fullmatch(address.removeprefix(_HOST))
            label = _MONTH.fullmatch(anchor.get_text(" ", strip=True))
            if not link or not label or label[1].casefold() not in _MONTHS:
                continue
            month = date(int(label[2]), _MONTHS[label[1].casefold()], 1)
            if month >= today.replace(day=1):
                continue
            prior = links.setdefault(month, link[1])
            if prior != link[1]:
                raise ValueError("Green River archive has conflicting monthly editions")
        if not links:
            raise ValueError("Green River archive has no identifiable completed monthly editions")
        month = max(links)
        months = (month, _previous_month(month), _previous_month(_previous_month(month)))
        if any(month not in links for month in months) or len({links[month] for month in months}) != 3:
            raise ValueError("Green River archive's latest three completed editions are missing or duplicated")
        return [(month, links[month]) for month in months]

    def _pdf(self, session, item):
        url = f"{_HOST}/Archive.aspx?ADID={item}"
        response = self._get(session, url)
        if response.is_redirect:
            target = urljoin(url, response.headers["Location"])
            if target != f"{_HOST}/ArchiveCenter/ViewFile/Item/{item}":
                raise ValueError("Green River archive redirected away from the official report")
            url, response = target, self._get(session, target)
        if (response.status_code != 200 or not response.content.startswith(b"%PDF-")
                or len(response.content) > 8_000_000):
            raise ValueError("Green River did not return a supported permit-report PDF")
        return response.content, url

    def _parse_report(self, content, month, url):
        expected_title = f"{month_name[month.month].upper()} {month.year}"
        titles, dates, permits = [], {}, []
        totals = None
        amounts = [Decimal(0), Decimal(0)]
        digest = sha256(content).hexdigest()
        with pdfplumber.open(BytesIO(content)) as report:
            if not 1 <= len(report.pages) <= 20:
                raise ValueError("Green River report has an unsupported page count")
            for page_number, page in enumerate(report.pages, 1):
                text = page.extract_text() or ""
                titles.extend(_TITLE.findall(text))
                tables = page.find_tables()
                if len(tables) != 1:
                    raise ValueError("Green River report is missing an identifiable table page")
                table, = tables
                rows = [tuple(_clean(value) for value in row) for row in table.extract()]
                if not rows:
                    raise ValueError("Green River report found an empty permit table")
                if rows[0] == _HEADER:
                    rows.pop(0)
                elif page_number == 1:
                    raise ValueError("Green River report's official columns changed")
                row_ids = [row[0] for row in rows if row and _ID.fullmatch(row[0])]
                if Counter(row_ids) != Counter(_ID.findall(text)) or not row_ids:
                    raise ValueError("Green River PDF table identities do not reconcile with the page text")
                _, top, right, bottom = table.bbox
                numbers = [word["text"] for word in page.crop((right, top, page.bbox[2], bottom)).extract_words()]
                if numbers != [str(i) for i in range(len(dates) + 1, len(dates) + len(row_ids) + 1)]:
                    raise ValueError("Green River printed row sequence is incomplete")
                for row in rows:
                    if len(row) != len(_HEADER) or totals is not None:
                        raise ValueError("Green River report has a changed table width or premature total")
                    if row[0] == "Total":
                        totals = [_money(value) for value in row[-2:]]
                        continue
                    number, kind, issued_text, description, address, contractor, code, value, fee = row
                    if not _ID.fullmatch(number) or number in dates:
                        raise ValueError("Green River report contains a missing or duplicate permit identity")
                    issue = datetime.strptime(issued_text, "%m/%d/%Y").date()
                    if (issue.year, issue.month) != (month.year, month.month):
                        raise ValueError("Green River permit issue date is outside the official report month")
                    dates[number] = issue
                    valuation, filing_fee = _money(value), _money(fee)
                    amounts[0] += valuation
                    amounts[1] += filing_fee
                    if not (kind.casefold() == "new construction" and code == "101" and _DETACHED.fullmatch(description)):
                        continue
                    if not address:
                        raise ValueError("Green River qualifying permit has no official jobsite")
                    permits.append(Permit(
                        state="WY", jurisdiction=self.name, permit_number=number, issued_date=issue.isoformat(),
                        permit_type=kind, building_use="Single family detached", address=address, units=1,
                        valuation=float(valuation), contractor=contractor if contractor.casefold() != "owner" and contractor else None,
                        source_name=self.source_name, source_url=f"{url}#page={page_number}",
                        raw={"source_pdf_page": page_number, "source_pdf_sha256": digest, "official_report_code": code},
                    ))
        if titles != [expected_title] or totals != amounts:
            raise ValueError("Green River issuer, reporting month or printed currency totals do not reconcile")
        return permits, dates

    def collect(self, session=None, today=None):
        if session is None:
            with requests.Session() as source:
                source.headers["User-Agent"] = "WyomingConstructionIntelligence/0.1 (+public-permit-research)"
                return self.collect(source, today)
        today = today or datetime.now(ZoneInfo("America/Denver")).date()
        page = self._get(session, self.source_url)
        if page.status_code != 200:
            raise ValueError("Green River archive did not return its official report index")
        editions = self._editions(page.content, today)
        permits, observed = [], {}
        for month, item in editions:
            content, url = self._pdf(session, item)
            rows, dates = self._parse_report(content, month, url)
            if observed.keys() & dates.keys():
                raise ValueError("Green River repeated a permit identity across report months")
            observed.update(dates)
            permits.extend(rows)
        latest, earliest = editions[0][0], editions[-1][0]
        covered_through = latest.replace(day=monthrange(latest.year, latest.month)[1])
        latest_issue = max(observed.values()).isoformat() if observed else "none in window"
        return CollectionResult(
            self.name, permits, self.source_url,
            f"City of Green River issued building reports for {earliest} through {covered_through}. "
            f"Reconciled {len(observed)} official rows across three reports; scope covers {len(permits)} "
            f"explicit new detached single-family homes. Latest official issue among all report rows: {latest_issue}. "
            "Other permit classes and Sweetwater County records are outside this scope.",
        )
