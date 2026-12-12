"""Read-only audit of exact Green River archive editions and the publish pipeline."""
import csv
from datetime import date
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from wyoming_permits import pipeline
from wyoming_permits.collectors.green_river import GreenRiverCollector
from wyoming_permits.storage import load_permits


def feed_map(folder):
    return {file.name: {item.findtext("guid"): item.findtext("pubDate")
                       for item in ElementTree.parse(file).findall(".//item")} for file in folder.glob("*.xml")}


def main():
    collector = GreenRiverCollector()
    with patch.object(collector, "_parse_report", wraps=collector._parse_report) as parser:
        result = collector.collect(today=date(2026, 12, 11))
    assert [(args[0][1].isoformat(), args[0][2].split("/")[-1]) for args in parser.call_args_list] == [
        ("2026-11-01", "1216"), ("2026-10-01", "1211"), ("2026-09-01", "1207")]
    assert "Reconciled 58 official rows" in result.note and "2026-11-25" in result.note
    permit, = result.permits
    assert (permit.jurisdiction, permit.permit_number, permit.issued_date, permit.address, permit.valuation) == (
        "Green River", "2026-233", "2026-10-06", "650 SHOSHONE AVE", 283918.0)
    assert permit.source_url == "https://www.grwyo.org/ArchiveCenter/ViewFile/Item/1211#page=1"
    assert permit.contractor == "Palmer Construction, Inc."
    assert permit.status is None
    _, november, _ = parser.call_args_list
    for args in parser.call_args_list:
        expected_month = {"09": 23, "10": 19, "11": 16}[args[0][1].isoformat()[5:7]]
        verified, rows = collector._parse_report(*args[0])
        assert len(rows) == expected_month
        if expected_month != 19:
            assert not verified

    with TemporaryDirectory() as temp:
        root = Path(temp)
        shutil.copytree("data", root / "data")
        shutil.copytree("public", root / "public")
        ledger = root / "data/permits.json"
        feed_path = root / "public/feeds"
        before, old_feeds = load_permits(ledger), feed_map(feed_path)
        with patch.object(pipeline, "COLLECTORS", [collector]):
            with patch.object(collector, "collect", return_value=result):
                pipeline.run(root)
                good = pipeline.run(root)["sources"][0]
            current, published_feeds = load_permits(ledger), feed_map(feed_path)
            assert current.keys() == before.keys() | {permit.key}
            for key, prior in before.items():
                expected = prior.to_dict()
                if key == permit.key:
                    expected["last_seen_at"] = good["last_success_at"]
                assert current[key].to_dict() == expected, key
            public = root / "public/data"
            rows = json.loads((public / "permits.json").read_text(encoding="utf-8"))["permits"]
            with (public / "permits.csv").open(encoding="utf-8", newline="") as stream:
                tabular = list(csv.DictReader(stream))
            fields = ("permit_number", "issued_date", "classification", "source_url")
            expected = (permit.permit_number, permit.issued_date, "SINGLE_FAMILY", permit.source_url)
            assert all([tuple(row[field] for field in fields) for row in data if row["jurisdiction"] == "Green River"]
                       == [expected] for data in (rows, tabular))
            assert permit.key in published_feeds["single-family.xml"]
            assert permit.key not in published_feeds["commercial.xml"] and permit.key not in published_feeds["multifamily.xml"]
            for name, old in old_feeds.items():
                assert all(item_date == published_feeds[name][item] for item, item_date in old.items()
                           if item in published_feeds[name])
            with patch.object(collector, "collect", side_effect=RuntimeError("fixture unavailable")):
                failure = pipeline.run(root)["sources"][0]
            assert failure["technical_status"] == "error" and failure["cached_qualifying_records"] == 1
            assert failure["last_success_at"] == good["last_success_at"]
            assert load_permits(ledger) == current and feed_map(feed_path) == published_feeds
    print(json.dumps({"accepted": identity(permit), "source": result.note, "preserved": len(before)}))


def identity(permit):
    return {"id": permit.permit_number, "date": permit.issued_date, "source_url": permit.source_url}


if __name__ == "__main__":
    main()
