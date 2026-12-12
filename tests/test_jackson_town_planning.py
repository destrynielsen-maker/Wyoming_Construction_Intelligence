import csv
import json
from pathlib import Path
import tempfile
import unittest

from wyoming_permits.jackson_town_planning import INTAKE, reviewed_snapshot, write_planning


class JacksonTownPlanningTests(unittest.TestCase):
    def test_town_actions_and_dockets_have_separate_dates(self):
        snapshot = reviewed_snapshot()
        health = snapshot["source_health"]
        self.assertEqual((health["case_count"], health["project_count"], health["observation_count"]), (3, 2, 4))
        self.assertEqual(health["latest_official_record_date"], "2026-11-09")
        self.assertEqual(health["latest_reviewed_meeting_date"], "2026-12-07")
        arts = [r for r in snapshot["observations"] if r["case_id"] == "P26-116"]
        self.assertEqual([r["confirmed_action_date"] for r in arts], [None, "2026-11-09"])
        self.assertEqual(len({r["case_key"] for r in arts}), 1)
        self.assertNotEqual(arts[0]["key"], arts[1]["key"])
        self.assertTrue(arts[1]["official_packet_url"].endswith("#page=7"))
        glenwood = [r for r in snapshot["observations"] if r["case_id"] in ("P24-018", "P26-072")]
        self.assertEqual(len({r["project_key"] for r in glenwood}), 1)
        self.assertEqual([r["confirmed_action_date"] for r in glenwood], [None, "2024-05-06"])

    def test_repeated_intake_preserves_ids(self):
        original = reviewed_snapshot()
        raw = json.loads(INTAKE.read_text(encoding="utf-8"))
        raw["observations"] *= 2
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(reviewed_snapshot(path), original)
            raw["observations"].append({**raw["observations"][0], "summary": "Another outcome"})
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting Town planning"):
                reviewed_snapshot(path)

    def test_json_csv_and_reader_contain_same_planning_rows(self):
        snapshot = reviewed_snapshot()
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            write_planning(data, snapshot)
            with (data / "jackson-town-planning.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["key"] for r in rows], [r["key"] for r in snapshot["observations"]])
            self.assertTrue(all(row["record_kind"] == "planning" for row in rows))
            html = (data / "jackson-town-planning.csv.html").read_text(encoding="utf-8")
            for row in rows:
                self.assertIn(row["official_evidence_url"], html)
            self.assertEqual(json.loads((data / "jackson-town-planning.json").read_text(encoding="utf-8")), snapshot)
