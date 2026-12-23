import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from zipfile import ZipFile
from fastapi.testclient import TestClient
from test_report_api import ReportApiTests, BASE
from src.dental_detection.advice_schema import migrate_advice_workspace
from src.dental_detection.draft_trash_schema import migrate_draft_trash_workspace
from src.dental_detection.case_trash_schema import migrate_case_trash_workspace
from src.dental_detection.report_trash_schema import migrate_report_trash_workspace
from src.dental_detection.history_trash_schema import migrate_history_trash_workspace
from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.review_store import canonical
from src.dental_detection.services.versioned_batch_report import VersionedBatchReport
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class BatchReportApiTests(ReportApiTests):
    def prepare_batch(self):
        for migrate in (migrate_advice_workspace, migrate_draft_trash_workspace,
                        migrate_case_trash_workspace, migrate_report_trash_workspace,
                        migrate_history_trash_workspace, migrate_batch_report_workspace):
            migrate(self.root)
        self.second = self.store.register_raw(self.owner, task_id=self.raw.task_id,
            image_id=self.raw.image_id, model_id="second", width=64, height=64, predictions=[])
        with self.store.connection(True) as connection:
            connection.execute("UPDATE detection_tasks SET status='partial' WHERE id=?", (self.raw.task_id,))
            refs = canonical(dict(models=[dict(model_id=value.model_id, raw_version=value.raw_version)
                                           for value in (self.raw, self.second)]))
            connection.execute("""INSERT INTO task_items
                (task_id,owner_user_id,patient_id,ordinal,upload_id,image_id,status,persistence_status,result_refs_json)
                VALUES (?,?,?,1,'synthetic-upload',?,'succeeded','not_requested',?)""",
                (self.raw.task_id, self.owner, self.patient, self.raw.image_id, refs))
            connection.executemany("""INSERT INTO task_items
                (task_id,owner_user_id,patient_id,ordinal,upload_id,status)
                VALUES (?,?,?,?,?,?)""", [
                    (self.raw.task_id, self.owner, self.patient, 0, "synthetic-failed", "failed"),
                    (self.raw.task_id, self.owner, self.patient, 2, "synthetic-cancelled", "cancelled"),
                ])

    def check(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text[:1500])
        return response.json()

    def test_bi102_batch_zip_locked_versions_recycle_and_restore(self):
        self.prepare_batch()
        started, release = Event(), Event()
        render = VersionedBatchReport.render_bound
        def delayed(renderer, payload, report, format):
            started.set()
            if not release.wait(30):
                raise RuntimeError("Batch render release timeout")
            return render(renderer, payload, report, format)
        with patch.object(VersionedBatchReport, "render_bound", delayed):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    boxes = self.edited_boxes()
                    formal, draft_revision = self.commit(client, headers, boxes)
                    body = dict(task_id=self.raw.task_id, format="zip", selections=[
                        dict(image_id=self.raw.image_id, model_id=self.raw.model_id,
                             target=dict(source="reviewed", revision_id=formal["revision"]["revision_id"])),
                        dict(image_id=self.second.image_id, model_id=self.second.model_id,
                             target=dict(source="raw", raw_version=self.second.raw_version)),
                    ])
                    request_headers = {**headers, "Idempotency-Key": "batch-original"}
                    accepted = self.check(client.post("/api/v1/reports/batch", headers=request_headers, json=body), 202)
                    report = accepted["report_id"]
                    route = f"/api/v1/reports/{report}/lifecycle"
                    try:
                        self.assertTrue(started.wait(10))
                        self.assertEqual(self.check(client.post("/api/v1/reports/batch", headers=request_headers, json=body), 202), accepted)
                        self.check(client.post(route, headers=headers, json=dict(expected_revision=0, trashed=True)), 409)
                        self.check(client.post("/api/v1/reports", headers={**headers, "Idempotency-Key": "single-busy"},
                            json=self.body_for(dict(source="raw", raw_version=self.raw.raw_version), "png")), 409)
                        boxes[0]["category"] = "Periapical_Lesion"
                        self.commit(client, headers, boxes, draft_revision)
                        second_route = f"/api/v1/reviews/{self.second.task_id}/{self.second.image_id}/{self.second.model_id}"
                        epoch = int(headers["X-Lease-Epoch"])
                        second_draft = self.check(client.put(second_route + "/draft", headers=headers, json=dict(
                            raw_version=self.second.raw_version, boxes=[boxes[1]], expected_draft_revision=0, epoch=epoch)))
                        second_formal = self.check(client.post(second_route + "/commit", headers=headers, json=dict(
                            expected_draft_revision=second_draft["draft_revision"], epoch=epoch)))
                        live = self.check(client.get("/api/v1/tasks/" + self.raw.task_id))["items"][1]
                        self.assertEqual(live["persistence_status"], "saved")
                        live_models = {m["model_id"]: m["revision_id"] for m in live["result_refs"]["models"]}
                        self.assertEqual(live_models[self.second.model_id], second_formal["revision"]["revision_id"])
                    finally:
                        release.set()
                    detail = self.wait_report(client, report)
                    self.assertEqual(detail["status"], "succeeded", detail)
                    self.assertEqual(detail["capability"], "batch_version_bound")
                    self.assertEqual(len(detail["batch_results"]), 2)
                    self.assertTrue(detail["batch_results"][0]["stale"])
                    self.assertEqual(detail["batch_results"][0]["target"], body["selections"][0]["target"])
                    data = self.download(client, report)
                    with ZipFile(io.BytesIO(data)) as archive:
                        manifest = json.loads(archive.read("detections.json"))
                        self.assertEqual(len(manifest["items"]), 2)
                        first = json.loads(archive.read("results/001/result.json"))
                        self.assertEqual([item["task_image_number"] for item in manifest["items"]], [2, 2])
                        self.assertEqual(first["task_image_number"], 2)
                        self.assertEqual(manifest["overview"]["重点关注图片"][0]["图片名称"], "002 " + first["original_name"])
                        self.assertIn("第2张影像", archive.read("results/001/summary.txt").decode())
                        by_id = {item["box_id"]: item for item in first["detections"]}
                        self.assertEqual(by_id["box-1"]["class"], "Impacted")
                        self.assertEqual(by_id["box-1"]["confidence"], 0.9)
                        self.assertIsNone(by_id[boxes[1]["box_id"]]["confidence"])
                        self.assertEqual(first["raw"]["predictions"][0]["category"], "Caries")
                        self.assertEqual(json.loads(archive.read("results/002/result.json"))["detections"], [])
                        outcomes = json.loads(archive.read("任务状态.json"))
                        self.assertEqual(outcomes["outcomes"][2]["status"], "cancelled")
                        refs = outcomes["outcomes"][1]["result_refs"]
                        self.assertTrue(refs["case_id"])
                        self.assertEqual({model["model_id"]: model["revision_id"] for model in refs["models"]},
                                         {self.raw.model_id: formal["revision"]["revision_id"], self.second.model_id: None})
                        self.assertEqual(outcomes["rows"][1]["病例保存"], "1/2 个模型已保存")
                        statistics = json.loads(archive.read("batch_overview.json"))["类别统计"]
                        unscored = next(row for row in statistics if row["类别"] == "Caries")
                        self.assertEqual((unscored["平均置信度"], unscored["最高置信度"]), ("", ""))
                        scored = next(row for row in statistics if row["类别"] == "Impacted")
                        self.assertEqual((scored["平均置信度"], scored["最高置信度"]), (0.9, 0.9))
                        self.assertIn("已取消", archive.read("failed_images.txt").decode("utf-8"))
                        self.assertIn("results/001/original.png", archive.namelist())
                    self.check(client.post(route, headers=headers, json=dict(expected_revision=0, trashed=True)))
                    self.assertEqual(self.check(client.get("/api/v1/reports"))["total"], 0)
                    self.assertEqual(self.check(client.get("/api/v1/reports?trashed=true"))["total"], 1)
                    self.assertEqual(self.download(client, report), data)
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            restored_root = Path(temporary) / "restored"
            restored = restore_workspace_backup(archive, restored_root, str(self.root), activate=False)
            self.assertEqual(restored["counts"]["batch_report_results"], 2)
            with api_runtime(restored_root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    self.assertEqual(self.download(client, report), data)
                    self.assertEqual(self.check(client.get(route))["state"], "trashed")
                    self.check(client.post(route, headers=headers, json=dict(expected_revision=1, trashed=False)))
                    self.assertEqual(self.check(client.get("/api/v1/reports"))["total"], 1)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)

    def test_bi103_batch_word_keeps_manual_scores_and_selected_advice(self):
        from docx import Document
        from src.dental_detection.advice_store import AdviceStore
        from src.dental_detection.schemas.advice import AdviceRequest
        self.prepare_batch()
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                boxes = self.edited_boxes()
                formal, _ = self.commit(client, headers, boxes)
                target = dict(source="reviewed", revision_id=formal["revision"]["revision_id"])
                advice = AdviceStore(self.root)
                selected = advice.submit(self.owner, "fixture-session", AdviceRequest(
                    task_id=self.raw.task_id, image_id=self.raw.image_id, model_id=self.raw.model_id,
                    target=target, mode="local"), "word-advice", "fixture-generation", {})
                execution = advice.claim()
                advice.finish(execution, dict(text="合成同版本建议 <script>仅为纯文本</script>", provider="local", warning_code=""))
                body = dict(task_id=self.raw.task_id, format="docx", selections=[
                    dict(image_id=self.raw.image_id, model_id=self.raw.model_id, target=target,
                         advice_id=selected.advice_id),
                    dict(image_id=self.second.image_id, model_id=self.second.model_id,
                         target=dict(source="raw", raw_version=self.second.raw_version)),
                ])
                accepted = self.check(client.post("/api/v1/reports/batch",
                    headers={**headers, "Idempotency-Key": "batch-word"}, json=body), 202)
                report = accepted["report_id"]
                detail = self.wait_report(client, report)
                self.assertEqual(detail["status"], "succeeded", detail)
                self.assertEqual(detail["batch_results"][0]["advice_id"], selected.advice_id)
                content = self.download(client, report)
                document = Document(io.BytesIO(content))
                text = "\n".join(paragraph.text for paragraph in document.paragraphs)
                self.assertIn(target["revision_id"], text)
                self.assertIn(self.second.raw_version, text)
                self.assertIn("合成同版本建议 <script>仅为纯文本</script>", text)
                self.assertTrue(any("第2张影像" in paragraph.text and self.second.model_id in paragraph.text
                                    for paragraph in document.paragraphs))
                tables = [[list(cell.text for cell in row.cells) for row in table.rows] for table in document.tables]
                focus = next(table for table in tables if "图片名称" in table[0])
                self.assertTrue(focus[1][focus[0].index("图片名称")].startswith("002 "))
                self.assertTrue(any("已取消" in cell for table in tables for row in table for cell in row))
                detections = next(table for table in tables if "置信度" in table[0] and "图像区域" in table[0])
                statistics = next(table for table in tables if "平均置信度" in table[0])
                unscored = next(row for row in statistics[1:] if row[0] == "Caries")
                self.assertEqual(unscored[-2:], ["", ""])
                score_column = detections[0].index("置信度")
                self.assertEqual(sorted(row[score_column] for row in detections[1:]), ["", "0.9"])
                self.assertGreaterEqual(len(document.inline_shapes), 4)
                if hasattr(self, "evidence_dir"):
                    (self.evidence_dir / "batch-report.docx").write_bytes(content)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)

    def test_bi104_restart_cleans_only_unreferenced_interrupted_batch_output(self):
        from src.dental_detection.report_store import ReportStore
        self.prepare_batch()
        reports = ReportStore(self.root)
        body = dict(task_id=self.raw.task_id, format="zip", selections=[
            dict(image_id=self.raw.image_id, model_id=self.raw.model_id,
                 target=dict(source="raw", raw_version=self.raw.raw_version)),
        ])
        # A persisted running job is the state left by a stopped process. No
        # live worker or process is killed to manufacture this fixture.
        accepted = reports.submit_batch(self.owner, "crashed-session", body, "original-key")
        execution = reports.claim()
        self.assertEqual(execution["id"], accepted.report_id)
        folder = self.root / "reports/versioned-batches" / accepted.report_id
        folder.mkdir(parents=True)
        pending, unpublished = folder / "report.pending", folder / "report.zip"
        pending.write_bytes(b"incomplete synthetic content")
        unpublished.write_bytes(b"unregistered synthetic content")
        other_file = folder / "keep.txt"
        other_file.write_bytes(b"not a managed output name")
        unknown = folder.parent / ("f" * 32) / "report.zip"
        unknown.parent.mkdir()
        unknown.write_bytes(b"no job record; do not scan or delete")
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                detail = self.check(client.get(f"/api/v1/reports/{accepted.report_id}"))
                self.assertEqual(detail["status"], "interrupted")
                self.assertEqual(detail["error_code"], "process_interrupted")
                self.assertFalse(pending.exists())
                self.assertFalse(unpublished.exists())
                self.assertEqual(other_file.read_bytes(), b"not a managed output name")
                self.assertEqual(unknown.read_bytes(), b"no job record; do not scan or delete")
                self.check(client.get(f"/api/v1/reports/{accepted.report_id}/download"), 409)
                self.assertEqual(reports.submit_batch(self.owner, "crashed-session", body, "original-key"), accepted)
                self.assertIsNone(reports.claim())
                fresh = self.check(client.post("/api/v1/reports/batch",
                    headers={**headers, "Idempotency-Key": "explicit-new-report"}, json=body), 202)
                self.assertNotEqual(fresh["report_id"], accepted.report_id)
                self.assertEqual(self.wait_report(client, fresh["report_id"])["status"], "succeeded")
                with ZipFile(io.BytesIO(self.download(client, fresh["report_id"]))) as archive:
                    self.assertEqual(json.loads(archive.read("detections.json"))["items"][0]["target"], body["selections"][0]["target"])
                # A repeated recovery cannot remove a registered success.
                reports.recover_interrupted()
                self.download(client, fresh["report_id"])
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
