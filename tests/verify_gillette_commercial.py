"""Read-only hosted acceptance for City of Gillette commercial new buildings."""
import csv
from datetime import date
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from wyoming_permits import pipeline
from wyoming_permits.collectors.gillette import GilletteCommercialCollector
from wyoming_permits.storage import load_permits


EXPECTED = {"BPC2026-0088": "2026-11-06", "BPC2026-0130": "2026-11-19", "BPC2026-0133": "2026-12-09"}


def identity(result):
    return {permit.permit_number: permit.issued_date for permit in result.permits}


def feeds(folder):
    return {file.name: {item.findtext("guid"): item.findtext("pubDate")
                       for item in ElementTree.parse(file).findall(".//item")}
            for file in folder.glob("*.xml")}


def exports(folder):
    rows = json.loads((folder / "permits.json").read_text(encoding="utf-8"))["permits"]
    with (folder / "permits.csv").open(encoding="utf-8", newline="") as source:
        table = list(csv.DictReader(source))
    columns = ("permit_number", "issued_date", "classification", "source_url")
    return [{row["permit_number"]: tuple(row[field] for field in columns)
             for row in candidates if row["permit_number"] in EXPECTED} for candidates in (rows, table)]


def main():
    collector = GilletteCommercialCollector()
    oct_result = collector.collect(today=date(2026, 10, 31), start=date(2026, 10, 1))
    nov_result = collector.collect(today=date(2026, 11, 30), start=date(2026, 11, 1))
    dec_result = collector.collect(today=date(2026, 12, 11), start=date(2026, 12, 1))
    assert "Reconciled 2 official GIS rows" in oct_result.note and not oct_result.permits
    assert "Reconciled 3 official GIS rows" in nov_result.note
    assert identity(nov_result) == {key: value for key, value in EXPECTED.items() if value[5:7] == "11"}
    assert identity(dec_result) == {"BPC2026-0133": "2026-12-09"}
    observed = collector.collect(today=date(2026, 12, 11))
    assert "Reconciled 7 official GIS rows" in observed.note and identity(observed) == EXPECTED
    assert observed == collector.collect(today=date(2026, 12, 11))
    assert all(permit.jurisdiction == "Gillette" and permit.contractor is None for permit in observed.permits)

    with TemporaryDirectory() as workspace:
        root = Path(workspace)
        shutil.copytree("data", root / "data")
        shutil.copytree("public", root / "public")
        store = root / "data/permits.json"
        feed_dir = root / "public/feeds"
        baseline = load_permits(store)
        before_rss = feeds(feed_dir)
        with patch.object(pipeline, "COLLECTORS", [collector]):
            with patch.object(collector, "collect", return_value=observed):
                first = pipeline.run(root)["sources"][0]
                replay = pipeline.run(root)["sources"][0]
            saved = load_permits(store)
            assert saved.keys() == baseline.keys() | {permit.key for permit in observed.permits}
            assert all(saved[key].to_dict() == permit.to_dict() for key, permit in baseline.items())
            current = exports(root / "public/data")
            assert current[0] == current[1] and {key: row[1] for key, row in current[0].items()} == EXPECTED
            assert {row[2] for row in current[0].values()} == {"COMMERCIAL"}
            active_rss = feeds(feed_dir)
            expected_keys = {permit.key for permit in observed.permits}
            assert expected_keys <= active_rss["commercial.xml"].keys()
            assert not (expected_keys & active_rss["single-family.xml"].keys())
            assert not (expected_keys & active_rss["multifamily.xml"].keys())
            for name, old_items in before_rss.items():
                new_items = active_rss[name]
                assert all(old_items[key] == new_items[key] for key in old_items.keys() & new_items.keys())
                if old_items.keys() - new_items.keys():
                    assert len(new_items) == 250 and new_items.keys() - old_items.keys() <= expected_keys
            with patch.object(collector, "collect", side_effect=RuntimeError("fixture unavailable")):
                failure = pipeline.run(root)["sources"][0]
            assert failure["technical_status"] == "error" and failure["cached_records"] == 3
            assert failure["last_success_at"] == replay["last_success_at"]
            assert load_permits(store) == saved and feeds(feed_dir) == active_rss
            assert first["qualifying_records"] == 3
    print(json.dumps({"accepted": EXPECTED, "source": observed.note, "history_preserved": len(baseline)}))


if __name__ == "__main__":
    main()
