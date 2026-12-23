from pathlib import Path
import json
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_task_api import BASE
from test_advice_api import AdviceApiTests, TOKEN
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.detection_preferences import DetectionPreferencesStore
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup
from src.dental_detection.review_store import digest


class DetectionSettingsTests(AdviceApiTests):
    def check(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text[:1200])
        return response.json()

    def test_bi105_settings_retry_cas_and_backup_preserve_workspace_defaults(self):
        # An existing format-4 document must remain readable without a write.
        preferences_path = self.root / "workspace/detection-preferences.json"
        initial_state = DetectionPreferencesStore(self.root).read(self.owner).model_dump(mode="json")
        initial_state["viewing"].pop("enable_compare")
        initial_state["advice"]["custom_prompt"] = "synthetic-instructions"
        legacy_receipt = dict(request_sha256="b" * 64,
            preferences_sha256=digest({key: initial_state[key] for key in ("detection", "viewing", "advice", "chat")}), revision=0, scope="all")
        preferences_path.write_text(json.dumps(dict(format=4, owner_id=self.owner, state=initial_state,
            state_sha256=digest(initial_state), receipts={"a" * 64: legacy_receipt})), encoding="utf-8")
        legacy_bytes = preferences_path.read_bytes()
        captured = dict(conf=0.41, iou=0.63, device="cpu", use_clahe=False, auto_save=False, model_ids=self.models)
        with self.store.connection(True) as connection:
            connection.execute("UPDATE detection_tasks SET parameters_json=? WHERE id=?", (json.dumps(captured), self.raw.task_id))
            connection.execute("INSERT INTO task_controls VALUES (?,?,?,?,0,NULL)", (self.raw.task_id, self.owner, "synthetic-old-session",
                json.dumps(dict(request=captured, prepared=dict(resolved_device="cpu", cuda_available=False,
                    models=[dict(model_id=self.models[0], imgsz=1280, class_map={"0": "Caries"}, path="synthetic-private-model-path")])))))
        with self.store.connection() as connection:
            original_parameters = connection.execute("SELECT parameters_json FROM detection_tasks WHERE id=?", (self.raw.task_id,)).fetchone()[0]
        started, release = Event(), Event()
        calls = []
        def generated(settings, messages, **kwargs):
            calls.append((settings.advice_style, settings.custom_prompt, settings.followup_click_action, settings.task_max_tokens))
            started.set()
            if not release.wait(10):
                raise RuntimeError("Synthetic advice was not released")
            return "synthetic advice"
        self.addCleanup(release.set)
        with patch("src.dental_detection.services.advice_engine.chat_completion", side_effect=generated), \
                api_runtime(self.root, passwords=self.passwords, settings_provider=self.ai_settings) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                initial = self.check(client.get("/api/v1/settings"))
                self.assertEqual(set(initial), {"revision", "updated_at", "detection", "viewing", "advice", "chat"})
                self.assertEqual(initial["advice"]["custom_prompt"], "synthetic-instructions")
                self.assertEqual(initial["revision"], 0)
                self.assertFalse(initial["detection"]["auto_save"])
                self.assertEqual(initial["viewing"], dict(enable_compare=True, magnifier_enabled=True, show_summary=False))
                self.assertEqual(preferences_path.read_bytes(), legacy_bytes)
                task_before = self.check(client.get("/api/v1/tasks/" + self.raw.task_id))
                self.assertEqual(task_before["parameters"]["conf"], 0.41)
                self.assertEqual(task_before["parameters"]["models"][0]["model_id"], self.models[0])
                self.assertEqual(task_before["parameters"]["models"][0]["input_size"], 1280)
                self.assertEqual(task_before["parameters"]["models"][0]["class_map"], {"0": "Caries"})
                self.assertNotIn("synthetic-private-model-path", json.dumps(task_before))
                wanted = {**initial["detection"], "model_ids": self.models, "auto_save": True, "use_clahe": True, "conf": 0.31}
                advice = dict(advice_style="医生版", custom_prompt="first-saved-prompt")
                chat = {**initial["chat"], "title_generation_mode": "AI 自动生成", "followup_click_action": "直接发送",
                    "title_generation_prompt": "title {{MESSAGES}}", "followup_generation_prompt": "next {{prompt}}",
                    "task_temperature": 0.4, "task_max_tokens": 256}
                body = dict(expected_revision=0, detection=wanted, viewing=dict(enable_compare=True, magnifier_enabled=False, show_summary=False), advice=advice, chat=chat)
                missing_compare = {**body, "viewing": {key: value for key, value in body["viewing"].items() if key != "enable_compare"}}
                self.check(client.put("/api/v1/settings", headers={**headers, "Idempotency-Key": "missing-compare"}, json=missing_compare), 422)
                first_headers = {**headers, "Idempotency-Key": "settings-first"}
                with patch.object(app.state.settings_backend.store, "update", side_effect=PermissionError("synthetic file permission failure")):
                    failed = self.check(client.put("/api/v1/settings", headers=first_headers, json=body), 500)
                self.assertEqual(failed["code"], "internal_error")
                self.assertTrue(self.check(client.get("/api/v1/session"))["authenticated"])
                self.assertEqual(preferences_path.read_bytes(), legacy_bytes)
                first = self.check(client.put("/api/v1/settings", headers=first_headers, json=body))
                self.assertEqual(first["revision"], 1)
                self.assertEqual(first["detection"], wanted)
                self.assertEqual(first["chat"], chat)
                self.assertNotIn("task_model", first["chat"])
                stored = json.loads(preferences_path.read_text(encoding="utf-8"))
                self.assertEqual(stored["format"], 5)
                self.assertEqual(stored["receipts"]["a" * 64]["scope"], "without_compare")
                self.assertEqual(self.check(client.put("/api/v1/settings", headers=first_headers, json=body)), first)
                accepted = self.submit_advice(client, headers, self.advice_body(mode="ai"))
                self.assertTrue(started.wait(10))
                # Later ordinary preferences must not change an admitted AI job.
                later_body = dict(expected_revision=1, detection={**wanted, "model_ids": wanted["model_ids"][:1]}, viewing=dict(enable_compare=False, magnifier_enabled=True, show_summary=True),
                    advice=dict(advice_style="患者版", custom_prompt="later-saved-prompt"),
                    chat={**chat, "followup_click_action": "填入输入框", "task_max_tokens": 384})
                self.check(client.put("/api/v1/settings", headers={**headers, "Idempotency-Key": "invalid-double"}, json={**later_body, "detection": wanted}), 422)
                later = self.check(client.put("/api/v1/settings", headers={**headers, "Idempotency-Key": "settings-later"}, json=later_body))
                self.assertEqual(later["revision"], 2)
                self.assertEqual(self.check(client.put("/api/v1/settings", headers=first_headers, json=body), 409)["code"], "revision_conflict")
                self.assertEqual(self.check(client.get("/api/v1/settings")), later)
                self.assertEqual(self.check(client.get("/api/v1/tasks/" + self.raw.task_id))["parameters"], task_before["parameters"])
                release.set()
                self.assertEqual(self.wait_advice(client, accepted["advice_id"])["provider"], "ai")
                following = self.submit_advice(client, headers, self.advice_body(mode="ai"), key="after-preference-change")
                self.assertEqual(self.wait_advice(client, following["advice_id"])["provider"], "ai")
                self.assertEqual(calls, [("医生版", "first-saved-prompt", "直接发送", 256), ("患者版", "later-saved-prompt", "填入输入框", 384)])
                self.assertNotIn(TOKEN, preferences_path.read_text(encoding="utf-8"))
        with self.store.connection() as connection:
            self.assertEqual(connection.execute("SELECT parameters_json FROM detection_tasks WHERE id=?", (self.raw.task_id,)).fetchone()[0], original_parameters)
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            restored_root = Path(temporary) / "restored"
            restored = restore_workspace_backup(archive, restored_root, str(self.root), activate=False)
            self.assertEqual(restored["counts"]["detection_preferences"], 1)
            self.assertEqual(DetectionPreferencesStore(restored_root).read(self.owner).model_dump(mode="json"), later)
            with api_runtime(restored_root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(self.check(client.get("/api/v1/settings")), later)
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
