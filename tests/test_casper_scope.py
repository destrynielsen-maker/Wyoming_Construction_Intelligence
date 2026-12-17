from datetime import date
from dataclasses import replace
import csv
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from wyoming_permits.classify import classify_permit
from wyoming_permits.storage import load_permits


CONTROLS = {
    "BLDR-027433-2026": ("2026-12-09", "2500 HEATHROW AVE CASPER WY"),
    "BLDR-027432-2026": ("2026-12-09", "4041 LOGAN CT CASPER WY"),
    "BLDR-027206-2026": ("2026-12-08", "3721 ASPEN PL CASPER WY"),
}


def feeds(root):
    return {f.name: {i.findtext("guid"): (i.findtext("pubDate"), i.findtext("link"))
                     for i in ElementTree.parse(f).findall("./channel/item")}
            for f in (root / "public/feeds").glob("*.xml")}


class CasperScopeTests(unittest.TestCase):
    def test_verified_scope_and_conflicting_work(self):
        store = load_permits(Path("data/permits.json"))
        controls = {p.permit_number: p for p in store.values() if p.jurisdiction == "Casper" and p.permit_number in CONTROLS}
        self.assertEqual(controls.keys(), CONTROLS.keys())
        for number, home in controls.items():
            self.assertEqual((home.issued_date, home.address), CONTROLS[number])
            home = replace(home, raw={**home.raw, "official_address_type": "Location"})
            self.assertEqual(classify_permit(replace(home)).classification, "SINGLE_FAMILY")
            for change in (dict(status="Applied"), dict(jurisdiction="Cody"), dict(address=""),
                           dict(raw={**home.raw, "official_address_type": None}),
                           dict(raw={**home.raw, "official_address_type": "Mailing"}),
                           dict(raw={**home.raw, "official_work_class": "Trade"}),
                           dict(raw={**home.raw, "official_issue_timestamp": None}),
                           dict(project_name="Install roofing and plumbing for a new single-family home"),
                           *(dict(project_name=home.project_name + " " + phrase) for phrase in (
                               "Foundation only", "Electrical by others", "ADU", "Separate permit", "Addition",
                               "Remodel", "re-roof", "pool", "revision", "temporary fence", "partial work"))):
                with self.subTest(number=number, change=change):
                    self.assertFalse(classify_permit(replace(home, **change)).qualifies)

    @unittest.skipUnless(os.environ.get("CASPER_VERIFY_ISSUES"), "Read-only hosted proof")
    def test_guest_issuance_and_retained_output(self):
        from wyoming_permits import pipeline
        from wyoming_permits.collectors.casper import CasperCollector

        collector = CasperCollector()
        first = collector.collect(today=date(2026, 12, 16))
        self.assertEqual(first.permits, collector.collect(today=date(2026, 12, 16)).permits)
        current = {p.permit_number: p for p in first.permits}
        self.assertEqual(len(first.permits), len(current))
        for number, expected in CONTROLS.items():
            p = current[number]
            self.assertEqual((p.issued_date, p.address), expected)
            self.assertEqual(classify_permit(p).classification, "SINGLE_FAMILY")
        before = load_permits(Path("data/permits.json"))
        original = feeds(Path("."))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for directory in ("public", "data"):
                shutil.copytree(directory, root / directory)
            # A failed first acquisition must leave old classifications and RSS untouched.
            with patch.object(pipeline, "COLLECTORS", [collector]), patch.object(
                collector, "collect", side_effect=RuntimeError("outage before acquiring the new location evidence")
            ):
                initial = pipeline.run(root)["sources"][0]
            self.assertEqual(initial["technical_status"], "error")
            self.assertEqual(before, load_permits(root / "data/permits.json"))
            self.assertEqual(original, feeds(root))
            with patch.object(pipeline, "COLLECTORS", [collector]), patch.object(
                collector, "collect", side_effect=(first, first, RuntimeError("isolated failure"))
            ):
                accepted, replay, failure = [pipeline.run(root)["sources"][0] for _ in range(3)]
            self.assertEqual(replay["qualifying_records"], accepted["qualifying_records"])
            self.assertEqual(failure["technical_status"], "error")
            self.assertEqual(failure["last_success_at"], replay["last_success_at"])
            store = load_permits(root / "data/permits.json")
            self.assertTrue(before.keys() <= store.keys())
            for k, old in before.items():
                saved = store[k]
                self.assertEqual((old.issued_date, old.first_seen_at), (saved.issued_date, saved.first_seen_at))
                if old.jurisdiction != "Casper" or old.permit_number not in CONTROLS:
                    self.assertEqual((old.classification, old.qualifies), (saved.classification, saved.qualifies))
            data = root / "public/data"
            permits = json.loads((data / "permits.json").read_bytes())["permits"]
            with (data / "permits.csv").open(encoding="utf-8-sig", newline="") as stream:
                exported = list(csv.DictReader(stream))
            def signature(rows):
                return {(r["jurisdiction"], r["permit_number"]): r["issued_date"] for r in rows}
            self.assertEqual(len(signature(permits)), len(permits))
            self.assertEqual(len(permits), len(exported))
            self.assertEqual(signature(permits), signature(exported))
            for number, (day, _) in CONTROLS.items():
                self.assertEqual(signature(permits)["Casper", number], day)
            after = feeds(root)
            self.assertEqual(original.keys(), after.keys())
            for name, old in original.items():
                for key in old.keys() & after[name].keys():
                    self.assertEqual(old[key], after[name][key])
            for number in CONTROLS:
                self.assertIn(current[number].key, after["single-family.xml"])
            print(first.note, len(before), len(store), len(permits))

