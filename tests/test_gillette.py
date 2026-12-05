from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlsplit
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from wyoming_permits.classify import classify_permit
from wyoming_permits.collectors import COLLECTORS
from wyoming_permits.collectors.gillette import GilletteCollector


def feature(object_id, permit, utc_date, **overrides):
    stamp = datetime.fromisoformat(utc_date).replace(tzinfo=timezone.utc)
    return {"attributes": {
        "ObjectID": object_id, "PMPERMIT_NUMBER": permit, "ISSUEDATE": int(stamp.timestamp() * 1000),
        "PMPERMITTYPE_NAME": "BI Building Residential", "PMPERMITWORKCLASS_NAME": "New Single Family Detached",
        "PMPERMITSTATUS_NAME": "Issued", "ADDRESS": "10 TEST STREET", "COST": 500_000, **overrides,
    }}


class GilletteTests(TestCase):
    def test_city_source_registration_and_verified_civil_dates(self):
        collector, = [candidate for candidate in COLLECTORS if candidate.name == "Gillette"]
        self.assertIsInstance(collector, GilletteCollector)
        self.assertEqual(urlsplit(collector.source_url).hostname, "gisportal.gillettewy.gov")
        self.assertEqual(urlsplit(collector.source_url).path.split("/")[-3:],
                         ["PLDevelopmentSummaryResidentialEnerGovMS", "MapServer", "0"])
        collector = GilletteCollector()
        collector.page_size = 1
        ids = {"objectIdFieldName": "ObjectID", "objectIds": [7, 2]}
        daylight = {"features": [feature(2, "BPR2026-0127", "2026-10-20T06:00:00")]}
        standard = {"features": [feature(7, "BPR2026-0185", "2026-11-23T07:00:00")]}
        with patch.object(collector, "_query", side_effect=[ids, daylight, standard, ids]) as query:
            result = collector.collect(object(), date(2026, 12, 5))
        output = [classify_permit(permit) for permit in result.permits]
        self.assertEqual([(p.key, p.issued_date, p.classification) for p in output], [
            ("WY|gillette|bpr2026-0185", "2026-11-23", "SINGLE_FAMILY"),
            ("WY|gillette|bpr2026-0127", "2026-10-20", "SINGLE_FAMILY"),
        ])
        self.assertIn("ISSUEDATE < TIMESTAMP '2026-12-06 00:00:00'", query.call_args.kwargs["where"])
        self.assertEqual([call.kwargs["objectIds"] for call in query.call_args_list[1:3]], ["2", "7"])
        self.assertEqual(parse_qs(urlsplit(output[0].source_url).query)["where"],
                         ["PMPERMIT_NUMBER = 'BPR2026-0185'"])

    def test_rejects_manufactured_unissued_and_missing_civil_boundaries(self):
        collector = GilletteCollector()
        for overrides, expected in (
            ({"PMPERMITWORKCLASS_NAME": "Manufactured Home- Private Lot"}, "detached-home scope"),
            ({"PMPERMITSTATUS_NAME": "Pending"}, "detached-home scope"),
            ({"ISSUEDATE": None}, "lacks an official issue date"),
            ({"ISSUEDATE": 1795417201000}, "issue-date encoding"),
        ):
            with self.subTest(overrides=overrides):
                row = feature(3, "BPR2026-0185", "2026-11-23T07:00:00", **overrides)["attributes"]
                with self.assertRaisesRegex(RuntimeError, expected):
                    collector._permit(row, date(2026, 11, 1), date(2026, 11, 30), ZoneInfo("America/Denver"))

    def test_identical_rows_fold_but_conflicting_records_fail(self):
        collector = GilletteCollector()
        date_to_check = date(2026, 12, 5)
        ids = {"objectIdFieldName": "ObjectID", "objectIds": [7, 9]}
        first = feature(7, "BPR2026-0185", "2026-11-23T07:00:00")
        same = feature(9, "BPR2026-0185", "2026-11-23T07:00:00")
        different = feature(9, "BPR2026-0185", "2026-11-23T07:00:00", ADDRESS="11 OTHER STREET")
        with patch.object(collector, "_query", side_effect=[ids, {"features": [first, same]}, ids]):
            self.assertEqual(len(collector.collect(object(), date_to_check).permits), 1)
        with patch.object(collector, "_query", side_effect=[ids, {"features": [first, different]}]):
            with self.assertRaisesRegex(RuntimeError, "official rows disagree"):
                collector.collect(object(), date_to_check)
