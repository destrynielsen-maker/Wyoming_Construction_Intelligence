from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

from wyoming_permits import pipeline
from wyoming_permits.collectors.base import CollectionResult
from wyoming_permits.collectors.laramie_county import LaramieCountyCollector
from wyoming_permits.collectors.laramie_county_current import LaramieCountyCurrentCollector, SMARTGOV_SOURCE_NAME
from wyoming_permits.models import Permit


class LaramieSourceRecoveryTests(TestCase):
    def setUp(self):
        self.collector = LaramieCountyCurrentCollector()
        self.monthly = Permit("WY", "Laramie County", "BP-26-01000", "2026-10-08", valuation=250000)
        self.guests = [
            Permit("WY", "Laramie County", "BP-26-01000", "2026-10-08", address="100 COUNTY ROAD"),
            Permit("WY", "Laramie County", "BP-26-01136", "2026-11-18", address="575 ROAD 138"),
            Permit("WY", "Laramie County", "BP-26-01234", "2026-11-23", address="UNKNOWN, Laramie County"),
        ]
        self.archive = CollectionResult(self.collector.name, [self.monthly], self.collector.landing_url)
        self.guest = CollectionResult(self.collector.name, self.guests, "https://co-laramie-wy.smartgovcommunity.com")

    def test_report_enrichment_survives_merged_source_results(self):
        with patch.object(LaramieCountyCollector, "collect", return_value=self.archive), patch(
            "wyoming_permits.collectors.laramie_county_current.LARAMIE_COUNTY_WY",
            Mock(collect=Mock(return_value=self.guest)),
        ):
            result = self.collector.collect()
        self.assertFalse(result.partial)
        self.assertEqual(result.permits, [self.monthly, self.guests[1]])
        self.assertEqual(result.permits[0].valuation, 250000)
        self.assertEqual(result.permits[1].source_name, SMARTGOV_SOURCE_NAME)
        self.assertIn("1 without a verified jobsite", result.note)

    def test_one_failed_source_reports_partial_and_two_failures_raise(self):
        no_report = RuntimeError("county report unavailable")
        no_guest = RuntimeError("county SmartGov unavailable")
        with patch.object(LaramieCountyCollector, "collect", side_effect=no_report), patch(
            "wyoming_permits.collectors.laramie_county_current.LARAMIE_COUNTY_WY",
            Mock(collect=Mock(side_effect=[self.guest, no_guest])),
        ):
            result = self.collector.collect()
            with self.assertRaisesRegex(RuntimeError, "County monthly reports.*County SmartGov"):
                self.collector.collect()
        self.assertEqual(len(result.permits), 2)
        status = pipeline._success(result, 2, {"records_seen": 1088}, "2026-12-08T00:00:00+00:00", date(2026, 12, 8), 45)
        self.assertEqual(status["technical_status"], "partial")
        self.assertEqual(status["status"], "degraded")
        self.assertEqual(status["volume_status"], "unknown")
        self.assertIn("County monthly reports refresh failed", status["note"])
