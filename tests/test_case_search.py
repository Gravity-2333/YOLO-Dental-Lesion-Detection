from test_legacy_case_api import LegacyCaseApiTests
from src.dental_detection.legacy_sources import import_legacy_summary
from src.dental_detection.case_publication import publish_review_case
from datetime import datetime, timezone


class CaseSearchTests(LegacyCaseApiTests):
    def test_bi92_search_membership_changes_only_after_publication(self):
        # The saved model is Caries, while the current unsubmitted draft is Impacted.
        legacy_id = import_legacy_summary(self.store, self.owner, dict(
            owner_user_id=self.owner, patient_id=self.patient_id, case_id="SEARCH-LEGACY",
            created_at="2020-02-03 04:05",
            display_name="saved matching result", detections=[dict(class_name="ignored", **{"class": "Impacted"}, confidence=0.9)]))
        import_legacy_summary(self.store, self.owner, dict(
            owner_user_id=self.owner, patient_id=self.patient_id, case_id="SEARCH-UNDATED", created_at="invalid-date",
            detections=[dict(**{"class":"Impacted"},confidence=0.9)]))
        before = self.store.database.read_bytes()
        with self.client(self.owner) as client:
            query = dict(keyword="  iMpAcTeD  ", patient_id=self.patient_id, page_size=1,
                         category="Impacted",attention="high",date_from="2020-02-03",
                         date_to=datetime.now(timezone.utc).date().isoformat())
            response = client.get("/api/v1/cases", params=query)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["total"], 1)
            self.assertEqual(response.json()["items"][0]["case_id"], legacy_id)
            detail = client.get(f"/api/v1/cases/{legacy_id}")
            self.assertEqual(detail.status_code, 200, detail.text)
            for identifier in (detail.json()["case_id"].upper(), legacy_id[:16], "search-legacy"):
                with self.subTest(identifier=identifier):
                    result = client.get("/api/v1/cases", params={**query, "keyword": identifier})
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json()["total"], 1)
                    self.assertEqual(result.json()["items"][0]["case_id"], legacy_id)
            outside_date = client.get("/api/v1/cases", params={**query, "keyword": legacy_id,
                                                               "date_from": "2020-02-04"})
            self.assertEqual(outside_date.status_code, 200, outside_date.text)
            self.assertEqual(outside_date.json()["total"], 0)
        self.assertEqual(self.store.database.read_bytes(), before)
        current = self.store.draft(self.owner, self.raw.raw_version)
        self.store.commit(self.owner, self.raw.raw_version, expected_draft_revision=current.draft_revision,
                          epoch=1, publish=publish_review_case)
        after_commit = self.store.database.read_bytes()
        with self.client(self.owner) as client:
            first = client.get("/api/v1/cases", params=query)
            second = client.get("/api/v1/cases", params={**query, "page": 2})
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(second.status_code, 200, second.text)
            self.assertEqual(first.json()["total"], 2)
            self.assertEqual(second.json()["total"], 2)
            self.assertEqual({first.json()["items"][0]["case_id"], second.json()["items"][0]["case_id"]},
                             {legacy_id, self.case_id})
            historical = client.get('/api/v1/cases', params={**query,'date_to':'2020-02-03'})
            self.assertEqual(historical.status_code,200,historical.text)
            self.assertEqual(historical.json()['total'],1)
            self.assertEqual(historical.json()['items'][0]['case_id'],legacy_id)
        self.assertEqual(self.store.database.read_bytes(), after_commit)
