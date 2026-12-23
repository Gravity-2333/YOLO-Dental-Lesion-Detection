import copy
from unittest.mock import patch

from fastapi.testclient import TestClient

from test_task_api import TaskApiTests, BASE, controlled_detection
from src.dental_detection.api.runtime import api_runtime


class CaseCommandTests(TaskApiTests):
    def prepare_case(self, client, headers, *, auto_save):
        upload = self.upload(client, headers)
        task = self.submit(client, headers, self.body([upload], auto_save=auto_save))["task_id"]
        item = self.wait(client, task)["items"][0]
        model = item["result_refs"]["models"][0]
        route = f'/api/v1/reviews/{task}/{item["image_id"]}/{model["model_id"]}'
        raw = client.get(route + "/raw").json()
        boxes = [dict(box_id=p["raw_box_id"], raw_box_id=p["raw_box_id"], source="model",
            category=p["category"], included=True, confirmed=False,
            rectangle={key: p[key] for key in ("x1", "y1", "x2", "y2")}) for p in raw["predictions"]]
        body = dict(task_id=task, image_id=item["image_id"], model_id=model["model_id"], title="manual", note="first")
        return route, raw, boxes, body

    def sync(self, client, headers, route, raw, boxes, revision):
        response = client.put(route + "/draft", headers=headers, json=dict(raw_version=raw["raw_version"],
            boxes=boxes, expected_draft_revision=revision, epoch=int(headers["X-Lease-Epoch"])))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_bi85_first_save_keeps_unsubmitted_draft_and_fences_old_client(self):
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=controlled_detection) as inference:
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    route, raw, boxes, body = self.prepare_case(client, headers, auto_save=False)
                    boxes[0]["category"] = "Impacted"
                    draft = self.sync(client, headers, route, raw, boxes, 0)
                    save_headers = {**headers, "Idempotency-Key": "save-draft"}
                    refused = client.post("/api/v1/cases", headers=save_headers, json=body)
                    self.assertEqual(refused.status_code, 409, refused.text)
                    self.assertEqual(refused.json()["code"], "draft_pending")
                    self.assertEqual(client.get(route + "/formal").status_code, 404)
                    body["preserve_draft"] = True
                    accepted = client.post("/api/v1/cases", headers=save_headers, json=body)
                    self.assertEqual(accepted.status_code, 200, accepted.text)
                    self.assertEqual(client.post("/api/v1/cases", headers=save_headers, json=body).json(), accepted.json())
                    changed = client.post("/api/v1/cases", headers=save_headers, json={**body, "note": "changed"})
                    self.assertEqual(changed.json()["code"], "idempotency_conflict")
                    formal = client.get(route + "/formal").json()
                    self.assertEqual(formal["revision"]["review_status"], "unreviewed")
                    self.assertEqual(formal["boxes"][0]["category"], raw["predictions"][0]["category"])
                    retained = client.get(route + "/draft").json()
                    self.assertEqual(retained["boxes"], draft["boxes"])
                    self.assertEqual(retained["draft_revision"], draft["draft_revision"] + 1)
                    stale = client.put(route + "/draft", headers=headers, json=dict(raw_version=raw["raw_version"], boxes=boxes,
                        expected_draft_revision=draft["draft_revision"], epoch=int(headers["X-Lease-Epoch"])))
                    self.assertEqual(stale.json()["code"], "revision_conflict")
                    self.assertEqual(client.get(route + "/raw").json(), raw)
                    case_id = accepted.json()["case_id"]
                self.assertEqual(inference.call_count, 2)
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    self.login(client)
                    self.assertEqual(client.get(route + "/draft").json(), retained)
                    self.assertEqual(client.get(route + "/formal").json(), formal)
                    self.assertEqual(len(client.get("/api/v1/cases/" + case_id).json()["models"]), 2)
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute("SELECT state FROM review_drafts WHERE raw_version=?", (raw["raw_version"],)).fetchone()[0], "active")
                        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_bi86_manual_save_keeps_latest_formal_and_new_draft(self):
        with patch("src.dental_detection.services.task_pipeline.detect_model", side_effect=controlled_detection):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    route, raw, boxes, body = self.prepare_case(client, headers, auto_save=True)
                    boxes[0]["category"] = "Impacted"
                    draft = self.sync(client, headers, route, raw, boxes, 0)
                    commit = client.post(route + "/commit", headers=headers, json=dict(expected_draft_revision=draft["draft_revision"], epoch=int(headers["X-Lease-Epoch"])))
                    self.assertEqual(commit.status_code, 200, commit.text)
                    formal = commit.json()
                    task_id = body["task_id"]
                    current = client.get(f"/api/v1/tasks/{task_id}").json()
                    listed = client.get("/api/v1/tasks").json()["items"]
                    self.assertEqual(next(task for task in listed if task["task_id"] == task_id), current)
                    refs = current["items"][0]["result_refs"]
                    case = client.get("/api/v1/cases/" + refs["case_id"]).json()
                    revisions = {model["model_id"]: model["revision_id"] for model in case["models"]}
                    self.assertEqual(revisions[body["model_id"]], formal["revision"]["revision_id"])
                    self.assertEqual({model["model_id"]: model["revision_id"] for model in refs["models"]}, revisions)
                    pending_boxes = copy.deepcopy(boxes)
                    pending_boxes[0]["included"] = False
                    retained = self.sync(client, headers, route, raw, pending_boxes, draft["draft_revision"])
                    save_headers = {**headers, "Idempotency-Key": "save-formal"}
                    refused = client.post("/api/v1/cases", headers=save_headers, json=body)
                    self.assertEqual(refused.json()["code"], "draft_pending")
                    saved = client.post("/api/v1/cases", headers=save_headers, json={**body, "preserve_draft": True})
                    self.assertEqual(saved.status_code, 200, saved.text)
                    self.assertEqual(client.get(route + "/formal").json(), formal)
                    self.assertEqual(client.get(route + "/draft").json(), retained)
                    detail = client.get("/api/v1/cases/" + saved.json()["case_id"]).json()
                    selected = next(model for model in detail["models"] if model["model_id"] == body["model_id"])
                    self.assertEqual(selected["revision_id"], formal["revision"]["revision_id"])
                    self.assertEqual(detail["title"], "")
                    self.assertEqual(client.get(route + "/raw").json(), raw)
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute("SELECT COUNT(*) FROM review_revisions WHERE raw_version=?", (raw["raw_version"],)).fetchone()[0], 2)
                        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
