from fastapi.testclient import TestClient
import subprocess
import sys
from test_review_store import ReviewStoreTests
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.legacy_source_schema import migrate_legacy_source_workspace
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.api.runtime import api_runtime, WorkspaceInUseError


class ApiRuntimeTests(ReviewStoreTests):
    def test_bi55_runtime_lock_login_and_patient_read(self):
        migrate_case_workspace(self.root)
        migrate_legacy_source_workspace(self.root)
        passwords = PasswordStore(self.root / "security/password.json")
        passwords.initialize(self.owner, "synthetic-runtime-password")
        before = self.store.database.read_bytes()
        with api_runtime(self.root, passwords=passwords) as app:
            contender = subprocess.run([sys.executable, "-c", """
import sys
from src.dental_detection.api.runtime import workspace_process_lock, WorkspaceInUseError
try:
    with workspace_process_lock(sys.argv[1]):
        pass
except WorkspaceInUseError:
    raise SystemExit(3)
""", str(self.root)], capture_output=True, text=True, timeout=30)
            self.assertEqual(contender.returncode, 3, contender.stderr)
            with TestClient(app, base_url="http://127.0.0.1:8001", raise_server_exceptions=False) as client:
                csrf = client.get("/api/v1/session/bootstrap").json()["csrf_token"]
                response = client.post("/api/v1/session/login", json={"password": "synthetic-runtime-password"},
                    headers={"Origin": "http://127.0.0.1:8001", "X-CSRF-Token": csrf})
                self.assertEqual(response.status_code, 200)
                response = client.get("/api/v1/patients")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["total"], 1)
                token = client.cookies.get("dental_session")
        with self.assertRaises(PermissionError):
            app.state.login_service.sessions.authenticate(token)
        with api_runtime(self.root, passwords=passwords):
            pass
        self.assertEqual(self.store.database.read_bytes(), before)
