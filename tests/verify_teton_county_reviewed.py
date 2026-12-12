"""Read the two official County records used for the reviewed edition."""

from hashlib import sha256
from io import BytesIO
import re
from urllib.parse import urldefrag
from urllib.request import Request, build_opener

from bs4 import BeautifulSoup
import pdfplumber

from wyoming_permits.teton_county_planning import reviewed_snapshot

from verify_sheridan_reviewed import ExactOfficialURL


def read_official_documents(snapshot):
    opener = build_opener(ExactOfficialURL)
    documents = {}
    for row in snapshot["observations"]:
        url, _ = urldefrag(row["official_evidence_url"])
        if url not in documents:
            request = Request(url, headers={"User-Agent": "WyomingConstructionIntelligence/0.1 (public planning evidence)"})
            with opener.open(request, timeout=18) as result:
                assert result.status == 200 and result.geturl() == url
                documents[url] = result.read(2_000_001)
            assert len(documents[url]) <= 2_000_000
    return documents


def verify_evidence(snapshot, documents):
    for row in snapshot["observations"]:
        url, page = urldefrag(row["official_evidence_url"])
        document = documents[url]
        case_id = row["case_id"]
        if page:
            assert sha256(document).hexdigest() == row["official_document_sha256"], case_id
            with pdfplumber.open(BytesIO(document)) as pdf:
                text = " ".join(pdf.pages[int(page.removeprefix("page=")) - 1].extract_text().split())
            if case_id == "DEV2026-0002":
                assert "Order granting approval of DEV2026-0002" in text
            else:
                assert "to approve SD2026-0004" in text and "at 550 W Deer Drive" in text and "with no conditions" in text
            assert "motion carried" in text
        else:
            # The action report sits inside the County's changing website template. Check the decision block.
            text = " ".join(BeautifulSoup(document, "html.parser").get_text(" ", strip=True).split())
            decision = re.search(
                r"Action Report\s+–\s+November 17, 2026.*?Matters from Planning and Development:\s*"
                r"New Business\s*APPROVED\s*Permit:\s*DEV2026-0003(.*?)(?=ADJOURN)", text
            )
            assert decision and all(value in decision[1] for value in (
                "Teton Pines Clubhouse", "11,992 sq ft", "3450 N. Clubhouse Drive"
            )), case_id
        print(f"Verified County disposition {case_id} on {row['event_date']}.")


if __name__ == "__main__":
    current = reviewed_snapshot()
    verify_evidence(current, read_official_documents(current))
