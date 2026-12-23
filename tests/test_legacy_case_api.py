from test_case_api import CaseApiTests
from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
from src.dental_detection.legacy_sources import import_legacy_summary


class LegacyCaseApiTests(CaseApiTests):
    def setUp(self):
        super().setUp()
        migrate_legacy_source_workspace(self.root)
        self.source_id = import_legacy_summary(self.store, self.owner, dict(
            owner_user_id=self.owner, patient_id=self.patient_id, case_id="OLD-7",
            created_at="2020-02-03 04:05", display_name="旧摘要", note="保留备注",
            model_path="SECRET_INTERNAL_PATH", report_path="SECRET_INTERNAL_PATH",
            model_results=[dict(model="old", model_path="SECRET_INTERNAL_PATH",
                review_history=[dict(action="edit", box_id="box-1", at="2020-02-03 04:05",
                    before={"box-1": {"class": "Caries", "included": True}},
                    after={"box-1": {"class": "Impacted", "included": False}},
                    internal_path="SECRET_INTERNAL_PATH")])]))

    def test_bi46_summary_list_and_safe_source_detail(self):
        before = self.store.database.read_bytes()
        with self.client(self.owner) as client:
            listing = client.get(f"/api/v1/cases?patient_id={self.patient_id}")
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(listing.json()["total"], 2)
            summary = next(item for item in listing.json()["items"] if item["case_id"] == self.source_id)
            self.assertEqual(summary["capability"], "summary_only")
            self.assertEqual(summary["legacy_saved_at"], "2020-02-03 04:05")
            self.assertEqual(summary["time_basis"], "imported")
            response = client.get(f"/api/v1/cases/{self.source_id}")
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertIsNone(data["image_id"])
            self.assertIsNone(data["original_asset_id"])
            self.assertEqual(data["models"], [])
            source = data["legacy_sources"][0]
            self.assertEqual(source["case_number"], "OLD-7")
            self.assertEqual(source["note"], "保留备注")
            self.assertEqual(source["histories"][0]["operations"][0]["after"]["box-1"],
                             {"category": "Impacted", "included": False})
            self.assertNotIn("SECRET_INTERNAL_PATH", response.text)
            self.assertNotIn("SECRET_INTERNAL_PATH", listing.text)
        self.assertEqual(self.store.database.read_bytes(), before)

    def test_bi47_foreign_legacy_source_hidden(self):
        with self.client("foreign") as client:
            response = client.get(f"/api/v1/cases/{self.source_id}")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("OLD-7", response.text)
