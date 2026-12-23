import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from uuid import uuid4
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from test_task_api import TaskApiTests, BASE
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.report_schema import migrate_report_workspace
from src.dental_detection.review_store import canonical, digest, now
from src.dental_detection.schemas.review import RawResult, FormalResult
from src.dental_detection.services.versioned_report import VersionedReport
from src.dental_detection.services.result_versions import ResultVersions
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class ReportApiTests(TaskApiTests):
    def setUp(self):
        super().setUp()
        migrate_report_workspace(self.root)

    def body_for(self, target, format):
        return dict(task_id=self.raw.task_id, image_id=self.raw.image_id, model_id=self.raw.model_id, target=target, format=format)

    def submit_report(self, client, headers, body, key="report-key"):
        response = client.post("/api/v1/reports", headers={**headers, "Idempotency-Key": key}, json=body)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def wait_report(self, client, report):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/reports/{report}")
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            if value["status"] not in {"queued", "running"}:
                return value
            time.sleep(0.02)
        self.fail("Report did not finish")

    def commit(self, client, headers, boxes, expected=0):
        route = f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}"
        epoch = int(headers["X-Lease-Epoch"])
        response = client.put(route + "/draft", headers=headers, json=dict(raw_version=self.raw.raw_version,
            expected_draft_revision=expected, epoch=epoch, boxes=boxes, all_confirmed=False))
        self.assertEqual(response.status_code, 200, response.text)
        draft = response.json()["draft_revision"]
        response = client.post(route + "/commit", headers=headers, json=dict(expected_draft_revision=draft, epoch=epoch))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json(), draft

    def edited_boxes(self):
        model = {**self.box, "category": "Impacted", "confirmed": False,
                 "rectangle": dict(x1=3, y1=4, x2=18, y2=25)}
        manual = dict(source="manual", box_id=uuid4().hex, category="Caries", included=True, confirmed=False,
                      confidence=None, rectangle=dict(x1=30, y1=30, x2=45, y2=45))
        return [model, manual]

    def download(self, client, report):
        response = client.get(f"/api/v1/reports/{report}/download")
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.assertTrue(response.headers["content-disposition"].startswith("attachment;"))
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        return response.content

    def test_bi66_raw_png_ignores_draft_and_restores_with_backup(self):
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                route = f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}/draft"
                response = client.put(route, headers=headers, json=dict(raw_version=self.raw.raw_version,
                    expected_draft_revision=0, epoch=int(headers["X-Lease-Epoch"]), boxes=self.edited_boxes(), all_confirmed=False))
                self.assertEqual(response.status_code, 200, response.text)
                body = self.body_for(dict(source="raw", raw_version=self.raw.raw_version), "png")
                with patch.object(ImageDraw.ImageDraw, "multiline_text", autospec=True,
                                  side_effect=ImageDraw.ImageDraw.multiline_text) as draw_caption:
                    accepted = self.submit_report(client, headers, body)
                    self.assertEqual(self.submit_report(client, headers, body), accepted)
                    report = accepted["report_id"]
                    detail = self.wait_report(client, report)
                self.assertEqual(detail["status"], "succeeded", detail)
                data = self.download(client, report)
                with Image.open(io.BytesIO(data)) as image:
                    manifest = json.loads(image.info["dental_result_source"])
                    draw_caption.assert_called_once()
                    _, position, caption = draw_caption.call_args.args
                    style = draw_caption.call_args.kwargs
                    self.assertEqual(caption.splitlines()[0], "未经人工复核")
                    self.assertEqual("".join(caption.splitlines()[1:]), "raw:" + self.raw.raw_version)
                    left, top, right, bottom = ImageDraw.Draw(image).multiline_textbbox(
                        position, caption, font=style["font"], spacing=style["spacing"])
                    self.assertTrue(0 <= left < right <= image.width)
                    self.assertTrue(self.raw.height <= top < bottom <= image.height)
                    box = self.raw.predictions[0]
                    center = (int((box.x1 + box.x2) / 2), int((box.y1 + box.y2) / 2))
                    self.assertEqual(image.getpixel(center), (0, 0, 0))
                    with image.crop((0, int(box.y2) + 1, self.raw.width, self.raw.height)) as below_box:
                        self.assertIsNotNone(below_box.getbbox())
                self.assertEqual(manifest["review_status"], "unreviewed")
                self.assertEqual(len(manifest["detections"]), 1)
                self.assertEqual(manifest["detections"][0]["class"], "Caries")
                self.assertEqual(manifest["detections"][0]["x1"], 1)
                self.assertFalse(detail["stale"])
                self.assertEqual(client.get("/api/v1/reports").json()["total"], 1)
        # Closed workers release the maintenance barrier before snapshotting.
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / "restored"
            restored = restore_workspace_backup(archive, target, str(self.root), activate=False)
            self.assertEqual(restored["counts"]["report_jobs"], 1)
            with api_runtime(target, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(client.get(f"/api/v1/reports/{report}").json(), detail)
                    self.assertEqual(self.download(client, report), data)

    def test_bi67_zip_keeps_accepted_revision_after_later_commit(self):
        started, release = Event(), Event()
        original_render = VersionedReport.render
        def delayed(snapshot, report, format):
            started.set()
            if not release.wait(30):
                raise RuntimeError("Test release timed out")
            return original_render(VersionedReport(self.root), snapshot, report, format)
        with patch.object(VersionedReport, "render", side_effect=delayed):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    boxes = self.edited_boxes()
                    first, draft = self.commit(client, headers, boxes)
                    body = self.body_for(dict(source="reviewed", revision_id=first["revision"]["revision_id"]), "zip")
                    report = self.submit_report(client, headers, body)["report_id"]
                    try:
                        self.assertTrue(started.wait(10))
                        boxes[0]["category"] = "Periapical_Lesion"
                        second, _ = self.commit(client, headers, boxes, draft)
                        self.assertNotEqual(first["revision"]["revision_id"], second["revision"]["revision_id"])
                    finally:
                        release.set()
                    detail = self.wait_report(client, report)
                    self.assertEqual(detail["status"], "succeeded", detail)
                    self.assertTrue(detail["stale"])
                    with ZipFile(io.BytesIO(self.download(client, report))) as archive:
                        manifest = json.loads(archive.read("result.json"))
                    by_id = {row["box_id"]: row for row in manifest["detections"]}
                    self.assertEqual(manifest["target"], body["target"])
                    self.assertEqual(by_id["box-1"]["class"], "Impacted")
                    self.assertEqual(by_id["box-1"]["x1"], 3)
                    self.assertEqual(by_id["box-1"]["confidence"], 0.9)
                    self.assertIsNone(by_id[boxes[1]["box_id"]]["confidence"])
                    self.assertEqual(manifest["raw"]["predictions"][0]["category"], "Caries")

    def test_bi68_word_preserves_manual_box_and_original_score(self):
        from docx import Document
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                formal, _ = self.commit(client, headers, self.edited_boxes())
                body = self.body_for(dict(source="reviewed", revision_id=formal["revision"]["revision_id"]), "docx")
                report = self.submit_report(client, headers, body)["report_id"]
                detail = self.wait_report(client, report)
                self.assertEqual(detail["status"], "succeeded", detail)
                document = Document(io.BytesIO(self.download(client, report)))
                self.assertIn(formal["revision"]["revision_id"], "\n".join(paragraph.text for paragraph in document.paragraphs))
                rows = document.tables[0].rows
                self.assertEqual(len(rows), 3)
                self.assertEqual(sorted(row.cells[3].text for row in rows[1:]), ["", "0.9"])
                self.assertTrue(any(row.cells[6].text == "3.0" for row in rows[1:]))

    def test_bi69_export_failure_keeps_formal_result_and_retries_new_key(self):
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                formal, _ = self.commit(client, headers, self.edited_boxes())
                body = self.body_for(dict(source="reviewed", revision_id=formal["revision"]["revision_id"]), "png")
                def fail_publication(execution, path):
                    self.assertTrue(path.is_file())
                    (path.parent / "keep.txt").write_text("unrelated file", encoding="utf-8")
                    raise OSError("injected publication failure")
                with patch.object(app.state.report_backend.worker.store, "finish", side_effect=fail_publication):
                    report = self.submit_report(client, headers, body)["report_id"]
                    detail = self.wait_report(client, report)
                    self.assertEqual(detail["status"], "failed", detail)
                    self.assertEqual(detail["error_code"], "report_generation_failed")
                folder = self.root / "reports" / "versioned" / report
                self.assertEqual({path.name for path in folder.iterdir()}, {"keep.txt"})
                current = self.store.formal(self.owner, self.raw.raw_version).model_dump(mode="json")
                self.assertEqual(current, formal)
                retry = self.submit_report(client, headers, body, key="retry")["report_id"]
                self.assertNotEqual(retry, report)
                self.assertEqual(self.wait_report(client, retry)["status"], "succeeded")
                self.download(client, retry)
                self.assertEqual(self.store.formal(self.owner, self.raw.raw_version).model_dump(mode="json"), formal)

    def test_bi70_foreign_revision_cannot_be_submitted(self):
        stamp = now()
        raw = RawResult(**{**self.raw.model_dump(), "raw_version": "foreign-raw", "task_id": "foreign-task", "image_id": "foreign-image"})
        box = {**self.box, "confirmed": False}
        formal = FormalResult(revision=dict(revision_id="foreign-revision", raw_version=raw.raw_version,
            parent_revision_id=None, review_status="unreviewed", all_confirmed=False, created_at=stamp), boxes=[box])
        with self.store.connection(True) as connection:
            connection.execute("INSERT INTO users VALUES ('foreign-owner','foreign-owner','foreign','owner',?,1)", (stamp,))
            connection.execute("INSERT INTO patients(id,owner_user_id,display_name,created_at,updated_at) VALUES ('foreign-patient','foreign-owner','foreign',?,?)", (stamp, stamp))
            connection.execute("INSERT INTO detection_tasks(id,owner_user_id,patient_id,status,model_name,created_at) VALUES ('foreign-task','foreign-owner','foreign-patient','succeeded','fixture',?)", (stamp,))
            connection.execute("""INSERT INTO image_assets
                SELECT 'foreign-image','foreign-owner','foreign-patient','foreign-task',original_name,storage_key,mime_type,
                       sha256,byte_size,width,height,metadata_scrubbed,created_at,asset_role FROM image_assets WHERE id=?""", (self.raw.image_id,))
            payload = raw.model_dump(mode="json")
            connection.execute("INSERT INTO raw_results VALUES (?,?,?,?,?,?,?,?,?)", (raw.raw_version, "foreign-owner", "foreign-patient",
                raw.task_id, raw.image_id, raw.model_id, digest(payload), canonical(payload), stamp))
            content = dict(boxes=[value.model_dump(mode="json") for value in formal.boxes], review_status="unreviewed", all_confirmed=False)
            connection.execute("INSERT INTO review_revisions VALUES (?,?,NULL,?,?,'user',?)",
                (formal.revision.revision_id, raw.raw_version, digest(content), canonical(formal.model_dump(mode="json")), stamp))
            target = dict(source="reviewed", revision_id=formal.revision.revision_id)
            from src.dental_detection.schemas.reports import ReviewedSource
            self.assertEqual(ResultVersions.bind(connection, "foreign-owner", task_id=raw.task_id, image_id=raw.image_id,
                model_id=raw.model_id, target=ReviewedSource(**target)).payload["target"], target)
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                response = client.post("/api/v1/reports", headers={**headers, "Idempotency-Key": "foreign"}, json=dict(
                    task_id=raw.task_id, image_id=raw.image_id, model_id=raw.model_id, target=target, format="zip"))
                self.assertEqual(response.status_code, 404, response.text)
                self.assertEqual(response.json()["code"], "resource_not_found")
