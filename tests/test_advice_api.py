import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from uuid import uuid4
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image

from test_report_api import ReportApiTests
from test_task_api import BASE
from src.dental_detection.advice_schema import migrate_advice_workspace
from src.dental_detection.advice_store import AdviceStore
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.schemas.advice import AdviceRequest
from src.dental_detection.settings_store import AiSettings
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup

TOKEN = "synthetic-private-ai-token-never-persist"


class AdviceApiTests(ReportApiTests):
    def setUp(self):
        super().setUp()
        migrate_advice_workspace(self.root)

    def ai_settings(self):
        return AiSettings(enabled=True, key_mode="直接 Key 值", api_key=TOKEN,
                          base_url="https://ai.invalid/v1", model="synthetic-ai-model", custom_prompt="synthetic-instructions")

    def advice_body(self, target=None, mode="local"):
        return dict(task_id=self.raw.task_id, image_id=self.raw.image_id, model_id=self.raw.model_id,
                    target=target or dict(source="raw", raw_version=self.raw.raw_version), mode=mode)

    def submit_advice(self, client, headers, body, key="advice-key"):
        response = client.post("/api/v1/advice", headers={**headers, "Idempotency-Key": key}, json=body)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def wait_advice(self, client, advice):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/advice/{advice}")
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            if value["status"] not in {"queued", "running"}:
                return value
            time.sleep(0.02)
        self.fail("Advice did not finish")

    def seed_advice(self, text):
        store = AdviceStore(self.root)
        accepted = store.submit(self.owner, "historical-session", AdviceRequest(**self.advice_body()),
                                uuid4().hex, uuid4().hex, {})
        execution = store.claim()
        store.finish(execution, dict(text=text, provider="local", warning_code=""))
        return accepted.advice_id

    def test_bi71_local_advice_and_png_share_raw_version_after_restore(self):
        settings = Mock(side_effect=AssertionError("Local advice must not access AI settings"))
        with patch("src.dental_detection.services.advice_engine.chat_completion", side_effect=AssertionError("No AI calls")):
            with api_runtime(self.root, passwords=self.passwords, settings_provider=settings) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    route = f"/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}/draft"
                    response = client.put(route, headers=headers, json=dict(raw_version=self.raw.raw_version,
                        expected_draft_revision=0, epoch=int(headers["X-Lease-Epoch"]), boxes=self.edited_boxes(), all_confirmed=False))
                    self.assertEqual(response.status_code, 200, response.text)
                    body = self.advice_body()
                    accepted = self.submit_advice(client, headers, body)
                    self.assertEqual(self.submit_advice(client, headers, body), accepted)
                    advice = self.wait_advice(client, accepted["advice_id"])
                    self.assertEqual(advice["status"], "succeeded", advice)
                    self.assertEqual(advice["provider"], "local")
                    self.assertFalse(advice["stale"])
                    filters = {key: body[key] for key in ("task_id", "image_id", "model_id")}
                    store = app.state.advice_backend.store
                    with patch.object(store, "connection", wraps=store.connection) as connections:
                        listing = client.get("/api/v1/advice", params=filters)
                        self.assertEqual(listing.status_code, 200, listing.text)
                        self.assertEqual(listing.json(), dict(page=1, page_size=20, total=1, items=[advice]))
                        self.assertEqual(connections.call_args_list.count(call()), 1)
                    beyond = 2 ** 63
                    empty = client.get("/api/v1/advice", params={**filters, "page": beyond})
                    self.assertEqual(empty.status_code, 200, empty.text)
                    self.assertEqual(empty.json(), dict(page=beyond, page_size=20, total=1, items=[]))
                    report_body = {**self.body_for(body["target"], "png"), "advice_id": accepted["advice_id"]}
                    report = self.submit_report(client, headers, report_body)["report_id"]
                    self.assertEqual(self.wait_report(client, report)["advice_id"], accepted["advice_id"])
                    data = self.download(client, report)
                    with Image.open(io.BytesIO(data)) as image:
                        manifest = json.loads(image.info["dental_result_source"])
                    self.assertEqual(manifest["target"], manifest["advice"]["target"])
                    self.assertEqual(manifest["advice"]["text"], advice["text"])
                    self.assertEqual(manifest["review_status"], "unreviewed")
                    self.assertEqual(len(manifest["detections"]), 1)
                    self.assertEqual(manifest["detections"][0]["class"], "Caries")
                    self.assertEqual(manifest["detections"][0]["x1"], 1)
            settings.assert_not_called()
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / "restored"
            restored = restore_workspace_backup(archive, target, str(self.root), activate=False)
            self.assertEqual(restored["counts"]["advice_jobs"], 1)
            self.assertEqual(restored["counts"]["report_jobs"], 1)
            with api_runtime(target, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(client.get('/api/v1/advice/' + accepted["advice_id"]).json(), advice)
                    self.assertEqual(self.download(client, report), data)

    def test_bi72_ai_failure_uses_current_local_advice_without_secrets(self):
        older = self.seed_advice("OLDER_ADVICE_MARKER")
        with patch("src.dental_detection.services.advice_engine.chat_completion", side_effect=RuntimeError(TOKEN + " private-provider-error")):
            with api_runtime(self.root, passwords=self.passwords, settings_provider=self.ai_settings) as app:
                engine = app.state.advice_backend.engine
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    formal, _ = self.commit(client, headers, self.edited_boxes())
                    body = self.advice_body(dict(source="reviewed", revision_id=formal["revision"]["revision_id"]), "ai")
                    accepted = self.submit_advice(client, headers, body)
                    advice = self.wait_advice(client, accepted["advice_id"])
                    self.assertEqual(advice["status"], "succeeded", advice)
                    self.assertEqual(advice["provider"], "local")
                    self.assertEqual(advice["warning_code"], "ai_failed")
                    self.assertIn("modified", advice["text"])
                    self.assertNotIn("OLDER_ADVICE_MARKER", advice["text"])
                    self.assertNotIn(TOKEN, json.dumps(advice))
                    self.assertTrue(client.get('/api/v1/advice/' + older).json()["stale"])
            self.assertEqual(engine._configs, {})
        self.assertNotIn(TOKEN.encode(), self.store.database.read_bytes())

    def test_bi73_late_ai_stays_with_accepted_revision_and_report(self):
        started, release = Event(), Event()
        captured = []
        def delayed(settings, messages, **kwargs):
            captured.append(messages)
            started.set()
            if not release.wait(30):
                raise RuntimeError("Test release timed out")
            return "<script>BOUND_AI_MARKER</script>"
        with patch("src.dental_detection.services.advice_engine.chat_completion", side_effect=delayed) as provider:
            with api_runtime(self.root, passwords=self.passwords, settings_provider=self.ai_settings) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    boxes = self.edited_boxes()
                    first, draft = self.commit(client, headers, boxes)
                    target = dict(source="reviewed", revision_id=first["revision"]["revision_id"])
                    body = self.advice_body(target, "ai")
                    accepted = self.submit_advice(client, headers, body)
                    try:
                        self.assertTrue(started.wait(10))
                        self.assertEqual(self.submit_advice(client, headers, body), accepted)
                        boxes[0]["category"] = "Periapical_Lesion"
                        self.commit(client, headers, boxes, draft)
                        takeover = client.post("/api/v1/edit-lease/takeover", headers=headers, json={"tab_id": "two", "confirmed": True})
                        self.assertEqual(takeover.status_code, 200)
                        headers = {**headers, "X-Tab-ID": "two", "X-Lease-Epoch": str(takeover.json()["epoch"])}
                    finally:
                        release.set()
                    advice = self.wait_advice(client, accepted["advice_id"])
                    self.assertEqual(advice["status"], "succeeded", advice)
                    self.assertEqual(advice["provider"], "ai")
                    self.assertEqual(advice["target"], target)
                    self.assertTrue(advice["stale"])
                    request = {**self.body_for(target, "zip"), "advice_id": accepted["advice_id"]}
                    report = self.submit_report(client, headers, request)["report_id"]
                    self.assertTrue(self.wait_report(client, report)["stale"])
                    with ZipFile(io.BytesIO(self.download(client, report))) as archive:
                        manifest = json.loads(archive.read("result.json"))
                        self.assertNotIn("<script>", archive.read("report.html").decode())
                        self.assertIn("&lt;script&gt;", archive.read("report.html").decode())
                    self.assertEqual(manifest["advice"]["target"], target)
                    by_id = {row["box_id"]: row for row in manifest["detections"]}
                    self.assertEqual(by_id["box-1"]["class"], "Impacted")
                    self.assertEqual(by_id["box-1"]["x1"], 3)
                    self.assertEqual(by_id["box-1"]["confidence"], 0.9)
                    self.assertIsNone(by_id[boxes[1]["box_id"]]["confidence"])
            self.assertEqual(provider.call_count, 1)
        sent = json.dumps(captured, ensure_ascii=False)
        for private in (TOKEN, self.owner, self.patient, self.raw.image_id, self.raw.raw_version, str(self.root), "data:image", "base64"):
            self.assertNotIn(private, sent)

    def test_bi74_report_refuses_advice_from_another_version(self):
        older = self.seed_advice("older-bound-advice")
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                formal, _ = self.commit(client, headers, self.edited_boxes())
                body = {**self.body_for(dict(source="reviewed", revision_id=formal["revision"]["revision_id"]), "zip"), "advice_id": older}
                response = client.post("/api/v1/reports", headers={**headers, "Idempotency-Key": "mismatch"}, json=body)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["code"], "advice_version_conflict")
                with self.store.connection() as connection:
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM report_jobs").fetchone()[0], 0)

    def test_bi75_restart_interrupts_pending_advice_without_ai_retry(self):
        completed = self.seed_advice("completed-history")
        store = AdviceStore(self.root)
        pending = store.submit(self.owner, "lost-session", AdviceRequest(**self.advice_body(mode="ai")),
                               "pending", uuid4().hex, {})
        store.claim()
        self.assertFalse(migrate_advice_workspace(self.root).migrated)
        with patch("src.dental_detection.services.advice_engine.chat_completion", side_effect=AssertionError("Must not retry")) as provider:
            with api_runtime(self.root, passwords=self.passwords, settings_provider=self.ai_settings) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    result = client.get('/api/v1/advice/' + pending.advice_id).json()
                    self.assertEqual(result["status"], "interrupted")
                    self.assertEqual(result["warning_code"], "process_interrupted")
                    self.assertEqual(result["text"], "")
                    old = client.get('/api/v1/advice/' + completed).json()
                    self.assertEqual(old["status"], "succeeded")
                    self.assertEqual(old["text"], "completed-history")
            provider.assert_not_called()
