import csv
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from wyoming_permits import pipeline
from wyoming_permits.collectors.smartgov_issued import TETON_COUNTY_WY, TOWN_OF_JACKSON
from wyoming_permits.storage import load_permits
from wyoming_permits.teton_county_planning import EXPORT, INTAKE, reviewed_snapshot

from verify_sheridan_reviewed import feeds


class TetonCountyPlanningTests(TestCase):
    def test_published_dates_and_decisions_stay_distinct(self):
        snapshot = reviewed_snapshot()
        health = snapshot["source_health"]
        self.assertEqual((health["case_count"], health["project_count"], health["observation_count"]), (3, 3, 3))
        self.assertEqual((health["latest_official_record_date"], health["next_edition_date"]),
                         ("2026-11-17", "2026-12-15"))
        self.assertEqual({row["case_id"]: row["key"].rsplit(":", 1)[1] for row in snapshot["observations"]}, {
            "DEV2026-0002": "approval_order_adopted", "SD2026-0004": "subdivision_replat_approved",
            "DEV2026-0003": "development_plan_approved",
        })
        for row in snapshot["observations"]:
            self.assertEqual(row["issuer"], "Teton County")
            self.assertEqual(row["record_kind"], "planning")
            self.assertEqual(row["event_date"], row["confirmed_action_date"])

    def test_repeat_input_and_reject_agendas_as_written_decisions(self):
        original = reviewed_snapshot()
        raw = json.loads(INTAKE.read_text(encoding="utf-8"))
        raw["observations"] *= 2
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(reviewed_snapshot(path), original)
            raw["observations"][-1] = {**raw["observations"][-1], "summary": "Conflicting revision"}
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting County planning decision"):
                reviewed_snapshot(path)
            row = raw["observations"][0]
            row["official_evidence_url"] = row["official_packet_url"]
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid reviewed County decision"):
                reviewed_snapshot(path)

    def test_republication_preserves_issued_records_and_rss_when_access_is_held(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            copytree("data", root / "data")
            copytree("public", root / "public")
            ledger = root / "data" / "permits.json"
            public_data = root / "public" / "data"
            original = load_permits(ledger)
            feed_path = root / "public" / "feeds"
            rss = feeds(feed_path)
            self.assertEqual(len(rss), 5)
            for issuer in ("Town of Jackson", "Teton County"):
                self.assertTrue(any(permit.jurisdiction == issuer for permit in original.values()))
            prior_planning = {p.name: p.read_bytes() for prefix in ("jackson-town", "sheridan-city")
                              for p in public_data.glob(f"{prefix}-planning.*")}
            self.assertEqual(len(prior_planning), 6)
            prior_health = pipeline._previous(public_data / "sources.json")
            with patch.object(pipeline, "COLLECTORS", [TOWN_OF_JACKSON, TETON_COUNTY_WY]):
                first = pipeline.run(root)
                planning = {p.name: p.read_bytes() for p in public_data.glob(f"{EXPORT}.*")}
                pipeline.run(root)
            self.assertEqual(load_permits(ledger), original)
            self.assertEqual(feeds(feed_path), rss)
            self.assertEqual({name: (public_data / name).read_bytes() for name in prior_planning}, prior_planning)
            self.assertEqual({p.name: p.read_bytes() for p in public_data.glob(f"{EXPORT}.*")}, planning)
            self.assertEqual(len(planning), 3)
            for source in first["sources"]:
                self.assertIn("collection paused", source["note"])
                self.assertEqual(source["last_attempt_at"], prior_health[source["source"]]["last_attempt_at"])
            payload = json.loads(planning[f"{EXPORT}.json"])
            self.assertEqual(payload, reviewed_snapshot())
            html = planning[f"{EXPORT}.csv.html"].decode()
            with (public_data / f"{EXPORT}.csv").open(encoding="utf-8", newline="") as stream:
                self.assertEqual([row["key"] for row in csv.DictReader(stream)],
                                 [row["key"] for row in payload["observations"]])
            for row in payload["observations"]:
                self.assertIn(row["official_evidence_url"], html)
