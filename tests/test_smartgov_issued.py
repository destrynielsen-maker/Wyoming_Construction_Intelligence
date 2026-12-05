import json
import subprocess
import unittest
from unittest.mock import patch

from wyoming_permits.classify import classify_permit
from wyoming_permits.collectors.smartgov_issued import SmartGovIssuedCollector, TOWN_OF_JACKSON


TETON_COUNTY_WY = SmartGovIssuedCollector(
    "Teton County", "county", "co-teton-wy.smartgovcommunity.com"
)


class WyomingSmartGovIssuedTests(unittest.TestCase):
    def row(self, collector=TOWN_OF_JACKSON, permit_number="B23-0244", issue="2026-11-02"):
        return {
            "number": permit_number,
            "issue": issue,
            "permitType": "B-Residential New Construction",
            "sourceUrl": (
                f"https://{collector.hostname}/PermittingPublic/PermitLandingPagePublic/"
                "Index/62b9a1ee-1af0-4da1-90c0-b013013f4ed3"
            ),
            "listIssue": issue,
            "status": "Issued",
        }

    def test_town_and_county_never_share_identity(self):
        town = TOWN_OF_JACKSON._permit(self.row())
        county = TETON_COUNTY_WY._permit(self.row(TETON_COUNTY_WY))
        self.assertEqual(town.issued_date, "2026-11-02")
        self.assertNotEqual(town.key, county.key)
        self.assertIsNone(town.building_use)

    @patch("wyoming_permits.collectors.smartgov_issued.subprocess.run")
    def test_success_reconciles_and_failure_raises(self, run):
        scope = {"count": 1, "type": "B-Residential New Construction", "start": "2026-11-01", "end": "2026-11-30"}
        data = {"scopes": [scope], "permits": [self.row()]}
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), "")
        result = TOWN_OF_JACKSON.collect()
        self.assertEqual(len(result.permits), 1)
        self.assertIn("2026-11-01 through 2026-11-30", result.note)
        run.return_value = subprocess.CompletedProcess([], 1, "", "public report unavailable")
        with self.assertRaisesRegex(RuntimeError, "public report unavailable"):
            TOWN_OF_JACKSON.collect()

    def test_town_cannot_publish_a_county_source_url(self):
        with self.assertRaisesRegex(RuntimeError, "outside the configured issuer"):
            TOWN_OF_JACKSON._permit(self.row(TETON_COUNTY_WY))

    def test_town_type_supports_residential_without_guessing_subtype(self):
        town = classify_permit(TOWN_OF_JACKSON._permit(self.row()))
        county = classify_permit(TETON_COUNTY_WY._permit(self.row(TETON_COUNTY_WY)))
        self.assertTrue(town.qualifies)
        self.assertEqual(town.classification, "RESIDENTIAL")
        self.assertEqual(town.score, 0)
        self.assertFalse(county.qualifies)


if __name__ == "__main__":
    unittest.main()
