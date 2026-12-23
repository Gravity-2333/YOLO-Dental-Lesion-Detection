from concurrent.futures import ThreadPoolExecutor
from threading import Event, current_thread
from unittest.mock import patch

from test_report_api import ReportApiTests
from src.dental_detection import workspace_maintenance as maintenance
from src.dental_detection.report_store import ReportStore
from src.dental_detection.services.report_worker import ReportWorker
from src.dental_detection.services.versioned_report import VersionedReport
from src.dental_detection.workspace_backup import create_workspace_backup


class HostMaintenanceTests(ReportApiTests):
    def test_bi106_maintenance_rejects_writes_and_resumes_accepted_report(self):
        reports = ReportStore(self.root)
        body = self.body_for(dict(source="raw", raw_version=self.raw.raw_version), "png")
        accepted = reports.submit(self.owner, "fixture-session", body, "before-maintenance")
        refused, started, release = Event(), Event(), Event()
        original_check = maintenance.require_writable
        renderer = VersionedReport(self.root)

        def observe_check():
            try:
                original_check()
            except maintenance.MaintenanceError:
                if current_thread().name == "dental-reports":
                    refused.set()
                raise

        def render(snapshot, report, format):
            started.set()
            if not release.wait(15):
                raise RuntimeError("Synthetic render release timeout")
            return renderer.render(snapshot, report, format)

        worker = ReportWorker(reports, render)
        with patch.object(maintenance, "require_writable", observe_check):
            try:
                with maintenance.host_maintenance():
                    worker.start()
                    self.assertTrue(refused.wait(5))
                    worker.require_available()
                    self.assertFalse(started.is_set())
                    with ThreadPoolExecutor(max_workers=1) as executor:
                        status = executor.submit(maintenance.public_status).result(timeout=5)
                        self.assertTrue(status["maintenance_active"])
                        self.assertEqual(status["active_operations"], 0)
                        denied = executor.submit(reports.submit, self.owner, "fixture-session", body, "during-maintenance")
                        self.assertIsInstance(denied.exception(timeout=5), maintenance.MaintenanceError)
                    # Host-owned nested writes are permitted; browser writes in
                    # other threads were rejected without waiting for this lock.
                    self.assertTrue(create_workspace_backup(str(self.root)).is_file())
                    self.assertEqual(reports.detail(self.owner, accepted.report_id).status, "queued")
                self.assertTrue(started.wait(5))
                self.assertEqual(maintenance.public_status()["active_operations"], 1)
                with self.assertRaises(maintenance.MaintenanceError):
                    with maintenance.host_maintenance():
                        self.fail("Maintenance entered while rendering")
            finally:
                release.set()
                worker.close()
        self.assertEqual(reports.detail(self.owner, accepted.report_id).status, "succeeded")
        with reports.connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM report_jobs").fetchone()[0], 1)
        self.assertEqual(maintenance.public_status()["active_operations"], 0)
        self.assertFalse(maintenance.public_status()["maintenance_active"])
        self.assertEqual(self.store.raw(self.owner, self.raw.raw_version), self.raw)
