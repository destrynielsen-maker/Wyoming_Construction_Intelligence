import csv
from html import escape
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from wyoming_permits.sheridan_planning import EXPORT, INTAKE, reviewed_snapshot, write_sheridan_planning


class SheridanPlanningTests(TestCase):
    def test_case_counts_dates_and_quantities_keep_their_meaning(self):
        snapshot = reviewed_snapshot()
        health = snapshot["source_health"]
        self.assertEqual((health["case_count"], health["project_count"], health["observation_count"]), (2, 2, 3))
        self.assertEqual(health["latest_official_record_date"], "2026-11-23")
        self.assertEqual(health["latest_reviewed_meeting_date"], "2026-12-07")
        self.assertEqual((health["next_regular_commission_date"], health["next_regular_council_date"]),
                         ("2026-12-14", "2026-12-21"))
        docket, recommendation, plat = snapshot["observations"]
        self.assertEqual(docket["case_key"], recommendation["case_key"])
        self.assertEqual(docket["project_key"], recommendation["project_key"])
        self.assertNotEqual(docket["key"], recommendation["key"])
        self.assertEqual([row["confirmed_action_date"] for row in (docket, recommendation, plat)],
                         [None, "2026-11-23", "2026-11-16"])
        self.assertEqual((docket["entry_count"], docket["entry_count_kind"], docket["sewer_capacity_equivalent_units"]),
                         (351, "contemplated_phase_units", 407))
        self.assertEqual((plat["entry_count"], plat["entry_count_kind"], plat["sewer_capacity_equivalent_units"]),
                         (7, "final_plat_lots", None))
        self.assertTrue(all(row["record_kind"] == "planning" and row["issuer"] == "City of Sheridan"
                            for row in snapshot["observations"]))

    def test_replayed_observations_are_idempotent_and_conflicts_fail(self):
        original = reviewed_snapshot()
        intake = json.loads(INTAKE.read_text(encoding="utf-8"))
        intake["observations"] *= 2
        with TemporaryDirectory() as folder:
            path = Path(folder) / "reviewed.json"
            path.write_text(json.dumps(intake), encoding="utf-8")
            self.assertEqual(reviewed_snapshot(path), original)
            intake["observations"][-1] = {**intake["observations"][-1], "summary": "Conflicting revision"}
            path.write_text(json.dumps(intake), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting City planning observation"):
                reviewed_snapshot(path)

    def test_reader_and_exports_show_the_same_rows_and_official_links(self):
        snapshot = reviewed_snapshot()
        with TemporaryDirectory() as folder:
            output = Path(folder)
            write_sheridan_planning(output, snapshot)
            with (output / f"{EXPORT}.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["key"] for r in rows], [r["key"] for r in snapshot["observations"]])
            document = (output / f"{EXPORT}.csv.html").read_text(encoding="utf-8")
            for row in rows:
                self.assertIn(escape(row["official_evidence_url"]), document)
                self.assertIn(escape(row["official_packet_url"]), document)
            self.assertEqual(json.loads((output / f"{EXPORT}.json").read_text(encoding="utf-8")), snapshot)
