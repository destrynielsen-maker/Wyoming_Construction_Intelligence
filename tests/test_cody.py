from datetime import date, datetime
import unittest
from unittest.mock import Mock

from wyoming_permits.classify import classify_permit
from wyoming_permits.collectors.cody import CodyCollector


def issued_row(object_id, number, title, code, *, case_type="B-CNEW ", stamp="2026-11-20T01:30:00+00:00"):
    return {
        "CaObjectId": object_id, "CaseNumber": number, "CaseName": title, "CaseType": case_type,
        "CaseTypeDesc": "New Build/Add/Alt", "DateIssued": int(datetime.fromisoformat(stamp).timestamp() * 1000),
        "Location": "70 Main St, Cody, WY", "ProjectCode": code, "ProjectDesc": "Official category",
    }


class CodyCollectorTest(unittest.TestCase):
    def setUp(self):
        self.collector = CodyCollector()
        self.collector.page_size = 2
        self.start = date(2026, 11, 1)
        self.end = date(2026, 11, 30)
        self.rows = [
            issued_row(11, "BLD2026-0088", "New building", "09NEWCOMMERCIAL"),
            issued_row(12, "BLD2026-0112", "New house", "01NSFDWELL", case_type="B-RNEW"),
            issued_row(13, "BLD2026-0133", "Interior completion of existing building", "09NEWCOMMERCIAL"),
            issued_row(14, "BLD2026-0118", "New food processing building", "10COMMERCIALADDALT"),
        ]

    def session(self, *, dropped=None, drifting_ids=False, annual_layer=True):
        session = Mock()
        id_requests = []

        def get(url, *, params, timeout):
            response = Mock()
            if url == self.collector.layer_directory:
                layers = [{"id": 2, "name": "Building Permits - Status = ISSUED"}]
                if annual_layer:
                    layers.append({"id": 7, "name": "Building Permits 2026"})
                response.json.return_value = {"layers": layers}
                return response
            self.assertTrue(url.endswith("/7/query"))
            self.assertEqual(params["where"],
                             "DateIssued >= TIMESTAMP '2026-11-01 06:00:00' AND DateIssued < TIMESTAMP '2026-12-01 07:00:00'")
            ids = [row["CaObjectId"] for row in self.rows]
            if "returnIdsOnly" in params:
                id_requests.append(True)
                if drifting_ids and len(id_requests) == 2:
                    ids.append(15)
                payload = {"objectIdFieldName": "CaObjectId", "objectIds": ids}
            elif "returnCountOnly" in params:
                payload = {"count": len(ids)}
            else:
                page_ids = {int(object_id) for object_id in params["objectIds"].split(",")}
                payload = {"features": [{"attributes": row} for row in self.rows
                                        if row["CaObjectId"] in page_ids and row["CaObjectId"] != dropped]}
            response.json.return_value = payload
            return response

        session.get.side_effect = get
        return session

    def test_exact_date_and_explicit_principal_scope_across_pages(self):
        session = self.session()
        result = self.collector.collect(session, self.end, start=self.start)
        permits = {permit.permit_number: classify_permit(permit) for permit in result.permits}
        self.assertEqual({key: p.classification for key, p in permits.items()},
                         {"BLD2026-0088": "COMMERCIAL", "BLD2026-0112": "SINGLE_FAMILY"})
        self.assertTrue(all(p.issued_date == "2026-11-19" for p in permits.values()))
        self.assertTrue(all(p.contractor is None and p.valuation is None for p in permits.values()))
        self.assertIn("CaseNumber+%3D+%27BLD2026-0088%27", permits["BLD2026-0088"].source_url)
        self.assertIn("4 unique issued Cityworks records", result.note)
        self.assertEqual(session.get.call_count, 6)

    def test_duplicate_permit_case_with_conflicting_dates_fails(self):
        self.rows.append(issued_row(15, "BLD2026-0088", "New building", "09NEWCOMMERCIAL",
                                    stamp="2026-11-21T01:30:00+00:00"))
        with self.assertRaisesRegex(RuntimeError, "conflicting rows"):
            self.collector.collect(self.session(), self.end, start=self.start)

    def test_missing_page_or_changed_ids_fails(self):
        with self.assertRaisesRegex(RuntimeError, "page did not reconcile"):
            self.collector.collect(self.session(dropped=13), self.end, start=self.start)
        with self.assertRaisesRegex(RuntimeError, "IDs changed during collection"):
            self.collector.collect(self.session(drifting_ids=True), self.end, start=self.start)

    def test_missing_year_or_empty_success_are_distinct(self):
        with self.assertRaisesRegex(RuntimeError, "issuance layer for each searched year"):
            self.collector.collect(self.session(annual_layer=False), self.end, start=self.start)
        self.rows = []
        result = self.collector.collect(self.session(), self.end, start=self.start)
        self.assertEqual(result.permits, [])
        self.assertIn("2026-11-01 through 2026-11-30", result.note)


if __name__ == "__main__":
    unittest.main()
