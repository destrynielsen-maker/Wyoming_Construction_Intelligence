from dataclasses import replace
import json
import subprocess
import unittest
from unittest.mock import patch

from wyoming_permits.classify import classify_permit
from wyoming_permits.collectors.base import SourceAccessHold
from wyoming_permits.collectors.smartgov_issued import (
    COUNTY_MIXED_RESIDENTIAL_TYPE, LARAMIE_COUNTY_WY, TETON_COUNTY_WY, TOWN_OF_JACKSON,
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
        collector = replace(TOWN_OF_JACKSON, access_hold=False)
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), "")
        result = collector.collect()
        self.assertEqual(len(result.permits), 1)
        self.assertIn("2026-11-01 through 2026-11-30", result.note)
        run.return_value = subprocess.CompletedProcess([], 1, "", "public report unavailable")
        with self.assertRaisesRegex(RuntimeError, "public report unavailable"):
            collector.collect()

    @patch("wyoming_permits.collectors.smartgov_issued.subprocess.run")
    def test_held_tenants_stop_before_launching_a_browser(self, run):
        for collector in (TOWN_OF_JACKSON, TETON_COUNTY_WY, LARAMIE_COUNTY_WY):
            with self.subTest(issuer=collector.name):
                with self.assertRaisesRegex(SourceAccessHold, f"{collector.hostname}/robots.txt"):
                    collector.collect()
        run.assert_not_called()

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

    @patch("wyoming_permits.collectors.smartgov_issued.pdfplumber.open")
    def test_county_requires_scope_beyond_mixed_native_case_type(self, open_pdf):
        row = {
            **self.row(TETON_COUNTY_WY, "BDR2026-0116", "2026-11-24"),
            "permitType": COUNTY_MIXED_RESIDENTIAL_TYPE,
            "pdfBase64": "JVBERi0=",
            "pdfUrl": "https://co-teton-wy.smartgovcommunity.com/Blob/example",
        }
        page = open_pdf.return_value.__enter__.return_value.pages.__getitem__.return_value
        cases = (
            ("New SFD appx 9900 SF gross. Existing home to be demolished.", [], True),
            ("Residential | New construction", ["RPM new SFD"], True),
            ("Residential | New construction", [], False),
            ("Residential Construction", ["Single-family dwelling"], False),
            ("Small shop for personal use 2555 sf", [], False),
            ("Remodel kitchen and bathroom", ["Single-family dwelling"], False),
            ("New home addition", [], False),
        )
        for description, structures, accepted in cases:
            with self.subTest(description=description, structures=structures):
                page.extract_text.return_value = (
                    "Building Permit Teton County, Wyoming\n"
                    f"{row['number']} {row['permitType']}\nPROJECT DESCRIPTION: {description}"
                )
                permits, note = TETON_COUNTY_WY._county_permits([
                    {**row, "structureDescriptions": structures},
                    {"permitType": row["permitType"], "issueUnverified": True},
                    {"permitType": row["permitType"]},
                ])
                self.assertIn("1 without a public permit document", note)
                self.assertIn("1 without a reconciled issue date", note)
                self.assertEqual(len(permits), int(accepted))
                if accepted:
                    permit = classify_permit(permits[0])
                    self.assertEqual((permit.classification, permit.issued_date), ("SINGLE_FAMILY", "2026-11-24"))
                    self.assertEqual(permit.raw["official_permit_pdf"], row["pdfUrl"])


if __name__ == "__main__":
    unittest.main()
