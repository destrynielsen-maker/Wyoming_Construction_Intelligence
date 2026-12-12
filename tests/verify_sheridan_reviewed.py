"""Read the exact official review documents and replay publication in temporary files."""

from hashlib import sha256
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urldefrag
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from wyoming_permits import pipeline
from wyoming_permits.collectors.gillette import GilletteCollector, GilletteCommercialCollector
from wyoming_permits.sheridan_planning import reviewed_snapshot
from wyoming_permits.storage import load_permits


class ExactOfficialURL(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify_evidence(snapshot):
    opener = build_opener(ExactOfficialURL)
    for row in snapshot["observations"]:
        url, _ = urldefrag(row["official_evidence_url"])
        request = Request(url, headers={"User-Agent": "WyomingConstructionIntelligence/0.1 (public planning evidence)"})
        with opener.open(request, timeout=18) as result:
            assert result.status == 200 and result.geturl() == url
            document = result.read(2_000_001)
        assert len(document) <= 2_000_000 and document.startswith(b"%PDF-")
        assert sha256(document).hexdigest() == row["official_document_sha256"], row["key"]
        print(f'Exact official PDF {row["case_id"]}, {row["event_date"]}.')


def feeds(folder):
    return {file.name: {item.findtext("guid"): (item.findtext("pubDate"), item.findtext("link"))
                        for item in ElementTree.parse(file).findall("./channel/item")}
            for file in folder.glob("*.xml")}


def verify_isolated_publication():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        copytree("data", root / "data")
        copytree("public", root / "public")
        ledger = root / "data" / "permits.json"
        public_data = root / "public" / "data"
        feed_path = root / "public" / "feeds"
        previous, feed_before = load_permits(ledger), feeds(feed_path)
        jackson_paths = tuple(public_data.glob("jackson-town-planning.*"))
        jackson = {file.name: file.read_bytes() for file in jackson_paths}
        assert len(jackson) == 3 and len(feed_before) == 5
        residential, commercial = GilletteCollector(), GilletteCommercialCollector()
        with patch.object(pipeline, "COLLECTORS", [residential, commercial]):
            with patch.object(residential, "collect", side_effect=TimeoutError("unavailable residential service")):
                with patch.object(commercial, "collect", side_effect=TimeoutError("unavailable commercial service")):
                    first = pipeline.run(root)
                    first_sheridan = {p.name: p.read_bytes() for p in public_data.glob("sheridan-city-planning.*")}
                    pipeline.run(root)
        assert load_permits(ledger) == previous
        assert feeds(feed_path) == feed_before
        assert {p.name: p.read_bytes() for p in jackson_paths} == jackson
        assert len(first_sheridan) == 3
        assert {p.name: p.read_bytes() for p in public_data.glob("sheridan-city-planning.*")} == first_sheridan
        assert [(source["technical_status"], source["cached_qualifying_records"])
                for source in first["sources"]] == [("error", 9), ("error", 3)]
        assert first["qualifying_stored"] == 260 and len(previous) == 1132
        print("Stored permits, issued RSS, Gillette retention and Jackson exports verified after reviewed replay.")


if __name__ == "__main__":
    verify_evidence(reviewed_snapshot())
    verify_isolated_publication()
