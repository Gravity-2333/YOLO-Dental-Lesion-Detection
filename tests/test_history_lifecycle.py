import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_report_api import ReportApiTests, BASE
from test_task_api import controlled_detection
from src.dental_detection.advice_schema import migrate_advice_workspace
from src.dental_detection.draft_trash_schema import migrate_draft_trash_workspace
from src.dental_detection.case_trash_schema import migrate_case_trash_workspace
from src.dental_detection.report_trash_schema import migrate_report_trash_workspace
from src.dental_detection.history_trash_schema import migrate_history_trash_workspace
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup
from src.dental_detection.history_lifecycle import HistoryLifecycle


class HistoryLifecycleTests(ReportApiTests):
    def setUp(self):
        super().setUp()
        for migrate in (migrate_advice_workspace, migrate_draft_trash_workspace, migrate_case_trash_workspace,
                        migrate_report_trash_workspace, migrate_history_trash_workspace):
            migrate(self.root)

    def check(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text[:1000])
        return response.json()

    def test_bi97_legacy_batch_fixed_selection_conflict_and_restore(self):
        path = self.root / "history/检测历史.jsonl"
        path.parent.mkdir(exist_ok=True)
        # Duplicate legacy IDs must remain independently addressable.
        entries = [dict(id="duplicate", patient_id="old-patient", image_name=str(i)) for i in range(2)]
        path.write_text("".join(json.dumps(item)+"\n" for item in entries), encoding="utf-8")
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                headers = self.login(client)
                preview_path = "/api/v1/history/legacy/recycle-preview?patient_reference=old-patient"
                preview = self.check(client.get(preview_path))
                self.assertEqual(len(preview["entries"]), 2)
                ids = [entry["resource_id"] for entry in preview["entries"]]
                route = f"/api/v1/history/legacy/{ids[1]}/lifecycle"
                self.check(client.post(route, headers=headers, json=dict(expected_revision=0, trashed=True)))
                body = {key: value for key,value in preview.items() if key != "skipped_running"}
                batch_headers = {**headers, "Idempotency-Key": "history-batch"}
                self.check(client.post("/api/v1/history/recycle-batch",headers=batch_headers,json=body),409)
                first = self.check(client.get(f"/api/v1/history/legacy/{ids[0]}/lifecycle"))
                self.assertEqual(first["revision"],0)
                self.check(client.post(route,headers=headers,json=dict(expected_revision=1,trashed=False)))
                preview = self.check(client.get(preview_path))
                body = {key:value for key,value in preview.items() if key != "skipped_running"}
                with path.open("a",encoding="utf-8") as stream:
                    stream.write(json.dumps(dict(id="later",patient_id="old-patient"))+"\n")
                before = hashlib.sha256(path.read_bytes()).hexdigest()
                result = self.check(client.post("/api/v1/history/recycle-batch",headers=batch_headers,json=body))
                self.assertEqual(result["count"],2)
                self.assertEqual(self.check(client.post("/api/v1/history/recycle-batch",headers=batch_headers,json=body)),result)
                normal = self.check(client.get("/api/v1/history/legacy?patient_reference=old-patient"))
                self.assertEqual([item["legacy_id"] for item in normal["items"]],["later"])
                trash = self.check(client.get("/api/v1/history/legacy?trashed=true&patient_reference=old-patient"))
                self.assertEqual(trash["total"],2)
                self.check(client.get(f"/api/v1/history/legacy/{ids[0]}"))
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),before)
        archive=create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temp:
            target=Path(temp)/"restored"
            restored=restore_workspace_backup(archive,target,str(self.root),activate=False)
            self.assertEqual(restored["counts"]["history_lifecycle"],2)
            with api_runtime(target,passwords=self.passwords) as app:
                with TestClient(app,base_url=BASE) as client:
                    headers=self.login(client)
                    preview=self.check(client.get(preview_path+"&trashed=false"))
                    body={key:value for key,value in preview.items() if key != "skipped_running"}
                    self.check(client.post("/api/v1/history/recycle-batch",headers={**headers,"Idempotency-Key":"restore-batch"},json=body))
                    self.assertEqual(self.check(client.get("/api/v1/history/legacy"))["total"],3)
                    self.assertEqual(HistoryLifecycle(target,None).state(self.owner,"legacy",ids[0])["state"],"active")

    def test_bi98_task_recycle_waits_for_completion_and_keeps_result(self):
        started, release = Event(), Event()
        def blocking(*args):
            started.set()
            if not release.wait(30):raise RuntimeError("Test release timeout")
            return controlled_detection(*args)
        with patch("src.dental_detection.services.task_pipeline.detect_model",side_effect=blocking):
            with api_runtime(self.root,passwords=self.passwords) as app:
                with TestClient(app,base_url=BASE) as client:
                    headers=self.login(client)
                    task=self.submit(client,headers,self.body([self.upload(client,headers)]))["task_id"]
                    route=f"/api/v1/history/task/{task}/lifecycle"
                    try:
                        self.assertTrue(started.wait(10))
                        self.check(client.post(route,headers=headers,json=dict(expected_revision=0,trashed=True)),409)
                        preview=self.check(client.get('/api/v1/history/task/recycle-preview',params={'patient_reference':self.patient}))
                        self.assertNotIn(task,[entry['resource_id'] for entry in preview['entries']])
                        self.assertGreaterEqual(preview['skipped_running'],1)
                    finally:release.set()
                    detail=self.wait(client,task)
                    self.assertEqual(detail['status'],'succeeded')
                    self.check(client.post(route,headers=headers,json=dict(expected_revision=0,trashed=True)))
                    self.assertEqual(self.check(client.get(f'/api/v1/tasks/{task}')),detail)
                    self.assertNotIn(task,[item['task_id'] for item in self.check(client.get('/api/v1/tasks'))['items']])
                    self.assertIn(task,[item['task_id'] for item in self.check(client.get('/api/v1/tasks?trashed=true'))['items']])
                    case=detail['items'][0]['result_refs']['case_id']
                    self.check(client.get(f'/api/v1/cases/{case}'))
                    self.check(client.post(route,headers=headers,json=dict(expected_revision=1,trashed=False)))
                    self.assertEqual(self.check(client.get(f'/api/v1/tasks/{task}')),detail)
