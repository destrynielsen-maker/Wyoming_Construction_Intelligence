from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

import requests

from wyoming_permits.collectors.green_river import GreenRiverCollector, _HEADER


def fixture_rows(value="$100,000.00", issued="10/6/2026"):
    return [_HEADER, ["2026-233", "New Construction", issued, "Single Family Dwelling (SFR).",
                     "650 EXAMPLE AVE", "Example Construction", "101", "$100,000.00", "$50.00"],
            ["Total", None, None, None, None, None, None, value, "$50.00"]]


def parse(rows, printed_row="1"):
    table = MagicMock()
    table.bbox = (40, 60, 702, 90)
    table.extract.return_value = rows
    page = MagicMock(bbox=(0, 0, 792, 612))
    page.find_tables.return_value = [table]
    page.extract_text.return_value = "CITY OF GREEN RIVER - BUILDING PERMIT REPORT - OCTOBER 2026\n2026-233"
    page.crop.return_value.extract_words.return_value = [{"text": printed_row}]
    with patch("wyoming_permits.collectors.green_river.pdfplumber.open") as opener:
        opener.return_value.__enter__.return_value = SimpleNamespace(pages=[page])
        return GreenRiverCollector()._parse_report(b"%PDF-fixture", date(2026, 10, 1), "https://www.grwyo.org/archive")


class GreenRiverTests(TestCase):
    def test_issuer_dates_totals_and_row_sequence(self):
        permits, dates = parse(fixture_rows())
        permit, = permits
        self.assertEqual((permit.key, permit.issued_date, permit.contractor),
                         ("WY|green river|2026-233", "2026-10-06", "Example Construction"))
        self.assertEqual(dates, {"2026-233": date(2026, 10, 6)})
        self.assertIsNone(permit.status)
        self.assertEqual(permit.raw["source_pdf_page"], 1)
        self.assertTrue(permit.source_url.endswith("#page=1"))
        with self.assertRaisesRegex(ValueError, "totals do not reconcile"):
            parse(fixture_rows(value="$50,000.00"))
        with self.assertRaisesRegex(ValueError, "outside the official report month"):
            parse(fixture_rows(issued="11/6/2026"))
        with self.assertRaisesRegex(ValueError, "row sequence is incomplete"):
            parse(fixture_rows(), printed_row="2")

    def test_known_archive_months_and_no_cross_host_or_broken_gap(self):
        html = """<a href="/Archive.aspx?ADID=1216">November 2026</a>
                  <a href="Archive.aspx?ADID=1211">October 2026</a>
                  <a href="/Archive.aspx?ADID=1207">September 2026</a>
                  <a href="https://not-city.example/Archive.aspx?ADID=1">October 2026</a>"""
        collect = GreenRiverCollector()
        self.assertEqual(collect._editions(html, date(2026, 12, 11)),
                         [(date(2026, 11, 1), "1216"), (date(2026, 10, 1), "1211"), (date(2026, 9, 1), "1207")])
        with self.assertRaisesRegex(ValueError, "missing or duplicated"):
            collect._editions(html.replace("September", "August"), date(2026, 12, 11))

    def test_redirect_must_match_same_city_report_and_enforces_spacing(self):
        client = MagicMock()
        client.get.return_value = SimpleNamespace(
            status_code=302, is_redirect=True, headers={"Location": "https://not-city.example/file.pdf"},
            raise_for_status=lambda: None,
        )
        collector = GreenRiverCollector()
        with self.assertRaisesRegex(ValueError, "redirected away"):
            collector._pdf(client, "1216")
        client.get.assert_called_once()
        with patch("wyoming_permits.collectors.green_river.sleep") as delay:
            collector._get(client, collector.source_url)
            self.assertGreater(delay.call_args.args[0], 0)

    def test_connect_timeout_retries_the_same_url_at_the_crawl_interval(self):
        collector = GreenRiverCollector()
        client = MagicMock()
        response = MagicMock()
        client.get.side_effect = [requests.ConnectTimeout(), response]
        with patch("wyoming_permits.collectors.green_river.monotonic", side_effect=[100, 100, 104, 110]):
            with patch("wyoming_permits.collectors.green_river.sleep") as delay:
                self.assertIs(collector._get(client, collector.source_url), response)
        delay.assert_called_once_with(6)
        self.assertEqual(client.get.call_count, 2)
        self.assertEqual(client.get.call_args_list[0], client.get.call_args_list[1])
        response.raise_for_status.assert_called_once_with()

    def test_timeouts_are_bounded_and_http_failures_are_not_retried(self):
        collector = GreenRiverCollector()
        client = MagicMock()
        client.get.side_effect = [requests.ConnectTimeout(), requests.ReadTimeout()]
        with patch("wyoming_permits.collectors.green_river.sleep"):
            with self.assertRaisesRegex(RuntimeError, r"timed out twice retrieving .+AMID=35"):
                collector._get(client, collector.source_url)
        self.assertEqual(client.get.call_count, 2)

        client.reset_mock(side_effect=True)
        client.get.return_value.raise_for_status.side_effect = requests.HTTPError("403")
        with patch("wyoming_permits.collectors.green_river.sleep"):
            with self.assertRaisesRegex(requests.HTTPError, "403"):
                collector._get(client, collector.source_url)
        client.get.assert_called_once()
