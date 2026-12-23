import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from test_advice_api import AdviceApiTests
from test_task_api import BASE
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.conversation_store import save_conversation
from src.dental_detection.review_store import canonical, digest, now
from src.dental_detection.schemas.conversations import ConversationCreate
from src.dental_detection.schemas.review import RawResult
from src.dental_detection.services.versioned_conversations import VersionedConversations, ConversationConflict
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class VersionedConversationTests(AdviceApiTests):
    def test_bi114_legacy_rename_failure_retry_later_title_and_backup_preserve_messages(self):
        path = save_conversation([dict(role="user", content="legacy question"), dict(role="assistant", content="legacy answer")],
            str(self.root), patient_id=self.patient, title="旧标题")
        payload = json.loads(path.read_bytes())
        payload["legacy_extra"] = {"keep": [1, 2, "original"]}
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        original = path.read_bytes()
        params = dict(patient_id=self.patient)
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                entry = client.get('/api/v1/conversations/legacy', params=params).json()['items'][0]
                source = entry['record_key']
                endpoint = '/api/v1/conversations/legacy/' + source + '/title'
                first_headers = {**headers, 'Idempotency-Key':'legacy-title-one'}
                body = dict(title='  第一 标题  ')
                with patch('src.dental_detection.services.legacy_conversation_rename.os.replace', side_effect=OSError('synthetic rename failure')):
                    self.assertEqual(client.post(endpoint, params=params, headers=first_headers, json=body).status_code, 503)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(list(path.parent.glob('*.pending')), [])
                response = client.post(endpoint, params=params, headers=first_headers, json=body)
                self.assertEqual(response.status_code, 200, response.text)
                first = response.json()
                self.assertEqual(first['source_record_key'], source)
                self.assertEqual(first['conversation']['title'], '第一 标题')
                self.assertNotEqual(first['conversation']['record_key'], source)
                renamed_bytes = path.read_bytes()
                self.assertEqual(client.post(endpoint, params=params, headers=first_headers, json=body).json(), first)
                self.assertEqual(path.read_bytes(), renamed_bytes)
                self.assertEqual(client.post(endpoint, params=params, headers=first_headers, json={'title':'different'}).status_code, 409)
                changed = json.loads(path.read_bytes())
                self.assertEqual(changed['messages'], payload['messages'])
                self.assertEqual(changed['legacy_extra'], payload['legacy_extra'])
                self.assertEqual(changed['created_at'], payload['created_at'])
                self.assertEqual(client.get('/api/v1/conversations/legacy/' + source, params=params).status_code, 404)
                later = client.post('/api/v1/conversations/legacy/' + first['conversation']['record_key'] + '/title',
                    params=params, headers={**headers,'Idempotency-Key':'legacy-title-two'}, json=dict(title='后来标题'))
                self.assertEqual(later.status_code, 200, later.text)
                final = later.json()['conversation']
                final_bytes = path.read_bytes()
                old_retry = client.post(endpoint, params=params, headers=first_headers, json=body)
                self.assertEqual(old_retry.status_code, 409, old_retry.text)
                self.assertEqual(old_retry.json()['code'], 'revision_conflict')
                self.assertEqual(path.read_bytes(), final_bytes)
                self.assertEqual(client.get('/api/v1/conversations/legacy', params={**params,'keyword':'后来'}).json()['total'], 1)
                self.assertNotIn('api_rename_receipts', json.dumps(final))
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / 'restored'
            restore_workspace_backup(archive, target, str(self.root), activate=False)
            self.assertEqual((target / path.relative_to(self.root)).read_bytes(), final_bytes)
            with api_runtime(target, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    result = client.get('/api/v1/conversations/legacy/' + final['record_key'], params=params)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json(), final)

    def test_bi101_rename_retry_never_reverts_a_later_title_or_changes_messages(self):
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                original = self.create_context(client, headers, self.conversation_body())
                identity = original["conversation_id"]
                endpoint = "/api/v1/conversations/" + identity + "/title"
                request = dict(expected_revision=0, title="  第一 标题  ")
                first_headers = {**headers, "Idempotency-Key": "first-rename"}
                response = client.post(endpoint, headers=first_headers, json=request)
                self.assertEqual(response.status_code, 200, response.text)
                first = response.json()
                self.assertEqual(first["title"], "第一 标题")
                self.assertEqual(first["revision"], 1)
                self.assertEqual(client.post(endpoint, headers=first_headers, json=request).json(), first)
                response = client.post(endpoint, headers={**headers, "Idempotency-Key": "later-rename"},
                    json=dict(expected_revision=1, title="后来的标题"))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["revision"], 2)
                response = client.post(endpoint, headers=first_headers, json=request)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["code"], "revision_conflict")
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                final = client.get("/api/v1/conversations/" + identity).json()
                self.assertEqual(final["title"], "后来的标题")
                self.assertEqual(final["revision"], 2)
                self.assertEqual(final["messages"], original["messages"])
                self.assertEqual(final["target"], original["target"])

    def test_bi100_legacy_chat_read_preserves_bytes_and_changed_content_invalidates_identity(self):
        path = save_conversation([dict(role="user", content="legacy question")], str(self.root),
                                 patient_id=self.patient, title="旧记录")
        original = path.read_bytes()
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                params = {"patient_id": self.patient, "keyword": "旧记录"}
                automatic = save_conversation([dict(role="user", content="automatic question")],
                    str(self.root), patient_id=self.patient, title="自动保存记录", retain_limit=5)
                automatic_bytes = automatic.read_bytes()
                os.utime(path, times=(1700000000, 1700000000))
                os.utime(automatic, times=(1700000001, 1700000001))
                all_records = {"patient_id": self.patient, "page_size": 1}
                for page, title in enumerate(("自动保存记录", "旧记录"), start=1):
                    result = client.get("/api/v1/conversations/legacy", params={**all_records, "page": page})
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json()["total"], 2)
                    self.assertEqual([item["title"] for item in result.json()["items"]], [title])
                self.assertEqual(automatic.read_bytes(), automatic_bytes)
                response = client.get("/api/v1/conversations/legacy", params=params)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["total"], 1)
                entry = response.json()["items"][0]
                key = entry["record_key"]
                response = client.get("/api/v1/conversations/legacy/" + key, params={"patient_id": self.patient})
                self.assertEqual(response.status_code, 200, response.text)
                detail = response.json()
                self.assertEqual(detail["capability"], "legacy_unbound")
                self.assertEqual(detail["messages"], [dict(role="user", content="legacy question", metadata=None)])
                self.assertNotIn("target", detail)
                self.assertNotIn(path.name, response.text)
                self.assertEqual(path.read_bytes(), original)
                changed = json.loads(original)
                changed["messages"].append(dict(role="assistant", content="later response"))
                path.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
                changed_bytes = path.read_bytes()
                self.assertEqual(client.get("/api/v1/conversations/legacy/" + key,
                    params={"patient_id": self.patient}).status_code, 404)
                refreshed = client.get("/api/v1/conversations/legacy", params=params).json()["items"][0]
                self.assertNotEqual(refreshed["record_key"], key)
                refreshed_detail = client.get("/api/v1/conversations/legacy/" + refreshed["record_key"],
                    params={"patient_id": self.patient}).json()
                self.assertEqual(refreshed_detail["messages"][-1]["content"], "later response")
                self.assertEqual(path.read_bytes(), changed_bytes)

    def test_bi99_title_search_filters_before_paging_without_rewriting_messages(self):
        legacy = save_conversation([dict(role="user", content="legacy")], str(self.root), patient_id=self.patient)
        legacy_bytes = legacy.read_bytes()
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                wanted = self.create_context(client, headers, self.conversation_body(title="Straße 复查"), "wanted")
                other = self.create_context(client, headers, self.conversation_body(title="Other"), "other")
                store = app.state.conversation_backend.store
                store.save_messages(self.owner, other["conversation_id"], expected_revision=0,
                    messages=[dict(role="user", content="STRASSE 复查")])
                snapshots = {path: path.read_bytes() for path in (self.root / "conversations/versioned").glob("*.json")}
                response = client.get("/api/v1/conversations", params={
                    "patient_id": self.patient, "keyword": "  STRASSE  ", "page": 1, "page_size": 1})
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertEqual(result["total"], 1)
                self.assertEqual([item["conversation_id"] for item in result["items"]], [wanted["conversation_id"]])
                response = client.get("/api/v1/conversations", params={
                    "patient_id": self.patient, "keyword": "STRASSE", "page": 2, "page_size": 1})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["items"], [])
                self.assertEqual(response.json()["total"], 1)
                response = client.get("/api/v1/conversations", params={"patient_id": "other-patient", "keyword": "STRASSE"})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["total"], 0)
                self.assertEqual({path: path.read_bytes() for path in snapshots}, snapshots)
        self.assertEqual(legacy.read_bytes(), legacy_bytes)

    def conversation_body(self, target=None, advice=None, title="versioned-conversation"):
        return dict(task_id=self.raw.task_id, image_id=self.raw.image_id, model_id=self.raw.model_id,
                    target=target or dict(source="raw", raw_version=self.raw.raw_version), title=title, advice_id=advice)

    def create_context(self, client, headers, body, key="context-key"):
        response = client.post("/api/v1/conversations", headers={**headers, "Idempotency-Key": key}, json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_bi76_version_context_messages_backup_and_legacy_file_preserved(self):
        legacy = save_conversation([dict(role="user", content="legacy conversation")], str(self.root), patient_id=self.patient)
        original = legacy.read_bytes()
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                advice = self.submit_advice(client, headers, self.advice_body())["advice_id"]
                self.assertEqual(self.wait_advice(client, advice)["status"], "succeeded")
                body = self.conversation_body(advice=advice)
                created = self.create_context(client, headers, body)
                self.assertEqual(self.create_context(client, headers, body), created)
                conversation = created["conversation_id"]
                self.assertEqual(created["target"], body["target"])
                self.assertEqual(created["advice_id"], advice)
                self.assertEqual(created["capability"], "version_context")
                self.assertEqual(created["messages"], [])
                store = app.state.conversation_backend.store
                saved = store.save_messages(self.owner, conversation, expected_revision=0,
                    messages=[dict(role="user", content="synthetic saved message")])
                self.assertEqual(saved.revision, 1)
                final = client.get('/api/v1/conversations/' + conversation).json()
                self.assertEqual(final["revision"], 1)
                self.assertEqual(final["messages"][0]["content"], "synthetic saved message")
                listing = client.get("/api/v1/conversations", params={"patient_id": self.patient}).json()
                self.assertEqual(listing["total"], 1)
                self.assertNotIn("messages", listing["items"][0])
                self.assertNotIn("owner_id", final)
                self.assertNotIn("result_context", final)
        self.assertEqual(legacy.read_bytes(), original)
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / "restored"
            restored = restore_workspace_backup(archive, target, str(self.root), activate=False)
            self.assertEqual(restored["counts"]["conversations"], 2)
            self.assertEqual(restored["counts"]["versioned_conversations"], 1)
            self.assertEqual((target / legacy.relative_to(self.root)).read_bytes(), original)
            with api_runtime(target, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(client.get('/api/v1/conversations/' + conversation).json(), final)

    def test_bi77_late_message_cas_refused_and_context_stays_stale(self):
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                boxes = self.edited_boxes()
                first, draft = self.commit(client, headers, boxes)
                target = dict(source="reviewed", revision_id=first["revision"]["revision_id"])
                created = self.create_context(client, headers, self.conversation_body(target))
                conversation = created["conversation_id"]
                store = app.state.conversation_backend.store
                saved = store.save_messages(self.owner, conversation, expected_revision=0,
                    messages=[dict(role="user", content="newer saved message")])
                boxes[0]["category"] = "Periapical_Lesion"
                self.commit(client, headers, boxes, draft)
                with self.assertRaises(ConversationConflict) as failure:
                    store.save_messages(self.owner, conversation, expected_revision=0,
                        messages=[dict(role="assistant", content="late server callback")])
                self.assertEqual(failure.exception.code, "revision_conflict")
                detail = client.get('/api/v1/conversations/' + conversation).json()
                self.assertTrue(detail["stale"])
                self.assertEqual(detail["target"], target)
                self.assertEqual(detail["revision"], saved.revision)
                self.assertEqual(detail["messages"][0]["content"], "newer saved message")

    def test_bi78_foreign_version_context_not_readable_or_listed(self):
        stamp = now()
        raw = RawResult(**{**self.raw.model_dump(), "raw_version": "foreign-raw", "task_id": "foreign-task", "image_id": "foreign-image"})
        with self.store.connection(True) as connection:
            connection.execute("INSERT INTO users VALUES ('foreign-owner','foreign-owner','foreign','owner',?,1)", (stamp,))
            connection.execute("INSERT INTO patients(id,owner_user_id,display_name,created_at,updated_at) VALUES ('foreign-patient','foreign-owner','foreign',?,?)", (stamp, stamp))
            connection.execute("INSERT INTO detection_tasks(id,owner_user_id,patient_id,status,model_name,created_at) VALUES ('foreign-task','foreign-owner','foreign-patient','succeeded','fixture',?)", (stamp,))
            connection.execute("""INSERT INTO image_assets
                SELECT 'foreign-image','foreign-owner','foreign-patient','foreign-task',original_name,storage_key,mime_type,
                       sha256,byte_size,width,height,metadata_scrubbed,created_at,asset_role FROM image_assets WHERE id=?""", (self.raw.image_id,))
            data = raw.model_dump(mode="json")
            connection.execute("INSERT INTO raw_results VALUES (?,?,?,?,?,?,?,?,?)", (raw.raw_version, "foreign-owner", "foreign-patient",
                raw.task_id, raw.image_id, raw.model_id, digest(data), canonical(data), stamp))
        store = VersionedConversations(self.root)
        foreign = store.create("foreign-owner", "foreign-session", ConversationCreate(task_id=raw.task_id, image_id=raw.image_id,
            model_id=raw.model_id, target=dict(source="raw", raw_version=raw.raw_version), title="foreign-title-marker"), "foreign-key")
        self.assertEqual(store.detail("foreign-owner", foreign.conversation_id).title, "foreign-title-marker")
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                response = client.get('/api/v1/conversations/' + foreign.conversation_id)
                self.assertEqual(response.status_code, 404, response.text)
                self.assertEqual(response.json()["code"], "resource_not_found")
                self.assertNotIn("foreign-title-marker", response.text)
                self.assertEqual(client.get("/api/v1/conversations").json()["total"], 0)
