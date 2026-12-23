import json
from pathlib import Path
import tempfile
import unittest

from fastapi import Depends
from fastapi.testclient import TestClient

from src.dental_detection.api.app import create_app
from src.dental_detection.api.config import ApiConfig
from src.dental_detection.api.dependencies import require_write
from src.dental_detection.login_service import LoginService
from test_session_api import PasswordFixture


class FrontendHostTests(unittest.TestCase):
    def host(self, *, mismatched=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / "assets").mkdir()
        (root / ".vite").mkdir()
        schema = create_app().state.api_schema_sha256
        (root / "build-meta.json").write_text(json.dumps({"build_id": "fixture-build", "api_schema_sha256": "0" * 64 if mismatched else schema, "mode": "application"}), encoding="utf-8")
        (root / ".vite/manifest.json").write_text(json.dumps({"index.html": {"file": "assets/main-12345678.js", "css": ["assets/main-12345678.css"]}}), encoding="utf-8")
        (root / "index.html").write_text('<!doctype html><div id="app"></div><script type="module" src="/assets/main-12345678.js"></script>', encoding="utf-8")
        (root / "third-party-notices.txt").write_text("fixture notice", encoding="utf-8")
        (root / "assets/main-12345678.js").write_text("console.log('fixture')", encoding="utf-8")
        (root / "assets/main-12345678.css").write_text("body { margin: 0; }", encoding="utf-8")
        (root / "private.env").write_text("not-a-public-file", encoding="utf-8")
        service = LoginService(PasswordFixture())
        app = create_app(ApiConfig(frontend_dist=str(root)), login_service=service)
        self.assertEqual(app.state.api_schema_sha256, schema)
        writes = []

        @app.post("/api/v1/contract-probe", include_in_schema=False)
        def probe(principal=Depends(require_write)):
            writes.append(principal)
            return {"written": True}

        client = TestClient(app, base_url="http://127.0.0.1:8001", raise_server_exceptions=False)
        self.addCleanup(client.close)
        headers = {"Origin": "http://127.0.0.1:8001", "X-Client-Build-ID": "fixture-build", "X-API-Schema-SHA256": schema}
        self.assertEqual(client.get("/api/v1/application").status_code, 401)
        pre = client.get("/api/v1/session/bootstrap").json()["csrf_token"]
        response = client.post("/api/v1/session/login", json={"password": "synthetic-test-password"}, headers={"Origin": headers["Origin"], "X-CSRF-Token": pre})
        self.assertEqual(response.status_code, 200)
        headers["X-CSRF-Token"] = response.json()["csrf_token"]
        return client, headers, writes, root

    def test_ac27_same_origin_snapshot_handshake_and_write(self):
        client, headers, writes, root = self.host()
        page = client.get("/workbench")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertIn("id=\"app\"", page.text)
        original = client.get("/assets/main-12345678.js")
        self.assertIn("immutable", original.headers["cache-control"])
        (root / "assets/main-12345678.js").write_text("changed-on-disk", encoding="utf-8")
        self.assertEqual(client.get("/assets/main-12345678.js").content, original.content)
        self.assertEqual(client.get("/private.env").status_code, 404)
        self.assertEqual(client.get("/assets/missing.js").status_code, 404)
        self.assertEqual(client.get("/api/v1/not-a-route").status_code, 404)
        self.assertTrue(client.get("/api/v1/application").json()["compatible"])
        lease = client.post("/api/v1/edit-lease/acquire", json={"tab_id": "fixture-tab"}, headers=headers)
        self.assertEqual(lease.status_code, 200)
        response = client.post("/api/v1/contract-probe", headers={**headers, "X-Tab-ID": "fixture-tab", "X-Lease-Epoch": str(lease.json()["epoch"])})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(writes), 1)

    def test_ac28_stale_client_build_cannot_write_but_can_release(self):
        client, headers, writes, _ = self.host()
        lease = client.post("/api/v1/edit-lease/acquire", json={"tab_id": "fixture-tab"}, headers=headers).json()
        stale = {**headers, "X-Client-Build-ID": "old-build", "X-Tab-ID": "fixture-tab", "X-Lease-Epoch": str(lease["epoch"])}
        response = client.post("/api/v1/contract-probe", headers=stale)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "client_version_mismatch")
        self.assertFalse(writes)
        released = client.post("/api/v1/edit-lease/release", headers=stale, json={"tab_id": "fixture-tab", "epoch": lease["epoch"]})
        self.assertEqual(released.status_code, 200)
        self.assertFalse(released.json()["writable"])

    def test_ac29_server_schema_mismatch_keeps_session_readable_and_blocks_editing(self):
        client, headers, writes, _ = self.host(mismatched=True)
        self.assertEqual(client.get("/api/v1/session").status_code, 200)
        self.assertFalse(client.get("/api/v1/application").json()["compatible"])
        acquire = client.post("/api/v1/edit-lease/acquire", json={"tab_id": "fixture-tab"}, headers=headers)
        self.assertEqual(acquire.status_code, 503)
        self.assertEqual(acquire.json()["code"], "frontend_unavailable")
        self.assertEqual(client.post("/api/v1/contract-probe", headers=headers).status_code, 503)
        self.assertFalse(writes)
