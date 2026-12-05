from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from wyoming_permits import pipeline
from wyoming_permits.classify import classify_permit
from wyoming_permits.collectors.base import CollectionResult
from wyoming_permits.collectors.casper import CasperCollector, _query_bound
from wyoming_permits.models import Permit
from wyoming_permits.storage import load_permits, save_permits


CRITERIA = {"PermitCriteria": {"IssueDateFrom": None, "IssueDateTo": None}}
FIRST = (date(2026, 11, 16), date(2026, 11, 21))
SECOND = (date(2026, 11, 22), date(2026, 11, 29))
EARLY_HOME = "BLDR-029000-2026"
EARLY_ID = "89840720-da56-4aca-9ad6-b50ef4979638"
GARAGE_ONLY = "BLDR-026037-2026"
RECENT_HOME = "BLDR-027200-2026"
RECENT_ID = "1826eb5e-4299-4368-8eb6-5eb4a0dd6271"
COMMERCIAL = "BLDC-025185-2026"
COMMERCIAL_ID = "21e0837a-3a58-4f17-872c-05b20f8d869e"


def record(number=EARLY_HOME, identity=EARLY_ID, **overrides):
    return {
        "CaseNumber": number, "CaseId": identity, "ModuleName": 2,
        "CaseType": "Building Residential - New Home Construction Permit", "CaseWorkclass": "New Construction",
        "CaseStatus": "Issued", "IssueDate": "2026-11-16T00:00:00", "ApplyDate": "2026-08-11T10:58:12",
        "Description": "Home with attached garage",
        "Address": {"AddressTypeName": "Location", "FullAddress": "1 SAMPLE STREET CASPER WY"},
        **overrides,
    }


def result(*records, total=None, pages=1):
    body = {"Success": True, "Result": {
        "EntityResults": list(records), "TotalFound": len(records) if total is None else total,
        "TotalPages": pages,
    }}
    return SimpleNamespace(json=lambda: body)


class CasperTests(unittest.TestCase):
    def setUp(self):
        self.casper = CasperCollector()
        self.zone = ZoneInfo("America/Denver")

    def test_two_windows_and_scopes_exclude_fees_due_and_nonprimary_permits(self):
        residential = record()
        commercial = record(
            COMMERCIAL, COMMERCIAL_ID, IssueDate="2026-11-19T00:00:00",
            CaseType="Building Commercial - New Construction", Description="New office",
        )
        foundation_only = record(
            "BLDR-027163-2026", "60a718a8-c184-4712-b8f2-b3e102dc13cb",
            CaseType="Building Residential - Foundation Only Permit", CaseWorkclass="Foundation Only",
        )
        garage_only = record(
            GARAGE_ONLY, "9757bb96-d951-4174-8662-b43727e706f6",
            Description="This is the building permit for the property. Garage only.",
        )
        recent = record(RECENT_HOME, RECENT_ID, IssueDate="2026-11-24T00:00:00")
        electrical_fees_due = record(
            "ELEC-027347-2026", "b4543bb1-049c-4d8c-ba01-5a563a2eb917",
            IssueDate="2026-11-24T00:00:00", CaseType="Permit Electrical - New Construction",
            CaseStatus="Fees Due", Description="New commercial building",
        )
        fees_due_building = record(
            "BLDR-027600-2026", "a651dcc8-ca25-4b01-a0cf-22a3aa007abc",
            IssueDate="2026-11-24T00:00:00", CaseStatus="Fees Due",
        )
        conflicting_work = record(
            "BLDC-026779-2026", "ddd85fc0-ddd3-4180-8ac3-55bf7cb87a3c",
            IssueDate="2026-11-24T00:00:00", CaseType="Building Commercial - New Construction",
            Description="Tenant improvement and foundation repair",
        )
        blank_scope = record(
            "BLDR-027599-2026", "d75be367-c342-473a-b3c2-0f2778e965d1", Description="",
        )
        with patch("wyoming_permits.collectors.casper._request", side_effect=[
            result(residential, commercial, foundation_only, garage_only, blank_scope),
            result(recent, electrical_fees_due, fees_due_building, conflicting_work),
        ]) as query:
            numbers, identities = set(), set()
            a, _ = self.casper._window(object(), CRITERIA, *FIRST, self.zone, numbers, identities)
            b, _ = self.casper._window(object(), CRITERIA, *SECOND, self.zone, numbers, identities)
        ids = [(p.key, p.issued_date, classify_permit(p).classification) for p in a + b]
        self.assertEqual(ids, [
            ("WY|casper|bldr-029000-2026", "2026-11-16", "SINGLE_FAMILY"),
            ("WY|casper|bldc-025185-2026", "2026-11-19", "COMMERCIAL"),
            ("WY|casper|bldr-027200-2026", "2026-11-24", "SINGLE_FAMILY"),
        ])
        self.assertEqual(a[0].raw["official_application_timestamp"], "2026-08-11T10:58:12")
        self.assertTrue(a[0].source_url.endswith(EARLY_ID))
        self.assertEqual(query.call_args_list[0].args[3]["PermitCriteria"]["IssueDateFrom"], "2026-11-16T07:00:00.000Z")
        self.assertEqual(query.call_args_list[1].args[3]["PermitCriteria"]["IssueDateTo"], "2026-11-29T07:00:00.000Z")
        self.assertEqual(_query_bound(date(2026, 7, 4), self.zone), "2026-07-04T06:00:00.000Z")

    def test_issue_dates_and_page_completeness_fail_closed(self):
        pages = [
            (result(record(), total=2), "incomplete"),
            (result(record(IssueDate=None)), "no official issue date"),
            (result(record(IssueDate="2026-11-22T00:00:00")), "outside the issue window"),
            (result(record(ModuleName=3)), "non-permit"),
        ]
        for payload, message in pages:
            with self.subTest(message=message), patch(
                "wyoming_permits.collectors.casper._request", return_value=payload,
            ):
                with self.assertRaisesRegex(RuntimeError, message):
                    self.casper._window(object(), CRITERIA, *FIRST, self.zone, set(), set())

    def test_retains_legacy_issuers_and_cached_casper_when_a_refresh_fails(self):
        with patch("wyoming_permits.collectors.casper._request", return_value=result(record())):
            permits, _ = self.casper._window(object(), CRITERIA, *FIRST, self.zone, set(), set())
        loaded = CollectionResult(self.casper.name, permits, self.casper.source_url)
        former = [Permit("WY", name, f"P-{i}", "2026-11-16", building_use="New home")
                  for i, name in enumerate(("Laramie County", "Town of Jackson", "Gillette"), 1)]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "data" / "permits.json"
            save_permits(data, former, "2026-11-17T00:00:00+00:00")
            with patch.object(pipeline, "COLLECTORS", [self.casper]):
                with patch.object(self.casper, "collect", return_value=loaded):
                    before = pipeline.run(root)["sources"][0]
                retained = load_permits(data)
                with patch.object(self.casper, "collect", side_effect=TimeoutError("casper source timeout")):
                    after = pipeline.run(root)["sources"][0]
            current = load_permits(data)
            self.assertEqual(set(current), {p.key for p in former + permits})
            self.assertEqual(current[permits[0].key].to_dict(), retained[permits[0].key].to_dict())
            self.assertEqual(after["technical_status"], "error")
            self.assertEqual(after["cached_records"], 1)
            self.assertEqual(after["last_success_at"], before["last_success_at"])
            rss = root / "public" / "feeds" / "single-family.xml"
            self.assertIn(permits[0].key, {node.text for node in ET.parse(rss).findall(".//guid")})
