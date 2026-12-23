from threading import Event
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_report_api import ReportApiTests, BASE
from src.dental_detection.advice_schema import migrate_advice_workspace
from src.dental_detection.draft_trash_schema import migrate_draft_trash_workspace
from src.dental_detection.case_trash_schema import migrate_case_trash_workspace
from src.dental_detection.report_trash_schema import migrate_report_trash_workspace
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.services.versioned_report import VersionedReport
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup
from src.dental_detection.report_lifecycle import ReportLifecycle


class ReportLifecycleTests(ReportApiTests):
    def test_bi96_report_recycle_preserves_download_and_backup(self):
        for migrate in (migrate_advice_workspace, migrate_draft_trash_workspace,
                        migrate_case_trash_workspace, migrate_report_trash_workspace):
            migrate(self.root)
        self.assertFalse(migrate_report_trash_workspace(self.root).migrated)
        started, release = Event(), Event()
        original = VersionedReport.render
        def delayed(renderer, snapshot, report, format):
            started.set()
            if not release.wait(30):
                raise RuntimeError("Test release timeout")
            return original(renderer, snapshot, report, format)
        def check(response, status=200):
            self.assertEqual(response.status_code, status, response.text[:1000])
            return response.json()
        with patch.object(VersionedReport, "render", delayed):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    report = self.submit_report(client, headers,
                        self.body_for(dict(source="raw", raw_version=self.raw.raw_version), "png"))["report_id"]
                    route = f"/api/v1/reports/{report}/lifecycle"
                    try:
                        self.assertTrue(started.wait(10))
                        self.assertEqual(check(client.post(route, headers=headers,
                            json=dict(expected_revision=0, trashed=True)), 409)["code"], "report_in_progress")
                        self.assertEqual(check(client.get(route))["revision"], 0)
                    finally:
                        release.set()
                    self.assertEqual(self.wait_report(client, report)["status"], "succeeded")
                    data = self.download(client, report)
                    self.assertEqual(check(client.post(route, headers=headers,
                        json=dict(expected_revision=0, trashed=True)))["revision"], 1)
                    self.assertEqual(check(client.get("/api/v1/reports"))["total"], 0)
                    self.assertEqual(check(client.get("/api/v1/reports?trashed=true"))["items"][0]["report_id"], report)
                    self.assertEqual(self.download(client, report), data)
        archive = create_workspace_backup(str(self.root))
        with TemporaryDirectory() as temp:
            target = Path(temp)/"restored"
            restored = restore_workspace_backup(archive, target, str(self.root), activate=False)
            self.assertEqual(restored["counts"]["report_lifecycle"], 1)
            self.assertEqual(ReportLifecycle(target, None).state(self.owner, report)["state"], "trashed")
            with api_runtime(target, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    self.assertEqual(self.download(client, report), data)
                    self.assertEqual(check(client.post(route, headers=headers,
                        json=dict(expected_revision=1, trashed=False)))["revision"], 2)
                    self.assertEqual(check(client.get("/api/v1/reports"))["total"], 1)
                    check(client.post(route, headers=headers, json=dict(expected_revision=0, trashed=True)),409)
                    self.assertEqual(check(client.get(route))["state"], "active")
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
