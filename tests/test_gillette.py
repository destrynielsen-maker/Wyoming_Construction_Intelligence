from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlsplit
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from wyoming_permits.classify import classify_permit
from wyoming_permits.collectors import COLLECTORS
from wyoming_permits.collectors.gillette import GilletteCollector, GilletteCommercialCollector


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

    def test_commercial_scope_provenance_and_successful_filter_empty(self):
        collector, = [candidate for candidate in COLLECTORS if candidate.name == "Gillette commercial"]
        self.assertIsInstance(collector, GilletteCommercialCollector)
        fields = {"PMPERMITTYPE_NAME": "BI Building Commercial", "PMPERMITWORKCLASS_NAME": "New Building "}
        eligible = feature(7, "BPC2026-0133", "2026-12-09T07:00:00", **fields, DESCRIPTION="New restaurant construction")
        other = feature(8, "BPC2026-0134", "2026-12-10T07:00:00", **fields, DESCRIPTION="New foundation only for office")
        ids = {"objectIdFieldName": "ObjectID", "objectIds": [8, 7]}
        with patch.object(collector, "_query", side_effect=[ids, {"features": [other, eligible]}, ids]) as query:
            result = collector.collect(object(), date(2026, 12, 11), date(2026, 12, 1))
        permit, = [classify_permit(permit) for permit in result.permits]
        self.assertEqual((permit.key, permit.classification, permit.issued_date),
                         ("WY|gillette|bpc2026-0133", "COMMERCIAL", "2026-12-09"))
        self.assertIsNone(permit.contractor)
        self.assertIn("CommercialEnerGovMS", permit.source_url)
        self.assertIn("Latest official issue in this source window: 2026-12-10", result.note)
        self.assertIn("DESCRIPTION", query.call_args_list[1].kwargs["outFields"])
        self.assertIn("ISSUEDATE >= TIMESTAMP '2026-12-01 00:00:00'", query.call_args.kwargs["where"])
        ids = {"objectIdFieldName": "ObjectID", "objectIds": [8]}
        with patch.object(collector, "_query", side_effect=[ids, {"features": [other]}, ids]):
            result = collector.collect(object(), date(2026, 12, 11))
        self.assertFalse(result.permits)
        self.assertIn("Reconciled 1 official GIS rows", result.note)

    def test_commercial_rejects_changed_description_and_truncated_page(self):
        collector = GilletteCommercialCollector()
        ids = {"objectIdFieldName": "ObjectID", "objectIds": [7]}
        fields = {"PMPERMITTYPE_NAME": "BI Building Commercial", "PMPERMITWORKCLASS_NAME": "New Building "}
        row = feature(7, "BPC2026-0133", "2026-12-09T07:00:00", **fields)
        with patch.object(collector, "_query", side_effect=[ids, {"features": [row]}]):
            with self.assertRaisesRegex(RuntimeError, "scope description field changed"):
                collector.collect(object(), date(2026, 12, 11))
        with patch.object(collector, "_query", side_effect=[ids, {"features": [], "exceededTransferLimit": True}]):
            with self.assertRaisesRegex(RuntimeError, "did not reconcile"):
                collector.collect(object(), date(2026, 12, 11))
