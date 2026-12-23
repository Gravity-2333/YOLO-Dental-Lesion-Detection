import hashlib
import json
from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from src.dental_detection.api.app import create_app
from src.dental_detection.api.case_backend import CaseBackend
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.login_service import LoginService


class LegacyHistoryApiTests(ReviewStoreTests):
    def test_bi95_authenticated_legacy_history_is_read_only_and_path_free(self):
        path = self.root / "history/检测历史.jsonl"
        path.parent.mkdir(exist_ok=True)
        entries = [{"id": str(index), "patient_id": "personal-self", "created_at": "2020-01-01T12:00:00",
            "image_name": f"image-{index}", "report_path": "C:/private/old-report.zip",
            "model_results": [{"model": "old-model", "model_path": "C:/private/model.pt", "detections": [
                {"class": "Caries", "confidence": 0.8, "x1": 0, "y1": 1, "x2": 2, "y2": 3}]}]} for index in range(2)]
        entries.append({**entries[0], "id": "other", "patient_id": "other-patient"})
        path.write_text("\n".join(json.dumps(item) for item in entries), encoding="utf-8")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        password = PasswordStore(self.root / "security/password.json")
        password.initialize(self.owner, "synthetic-legacy-history-password")
        login = LoginService(password)
        app = create_app(login_service=login, case_backend=CaseBackend(self.root))
        base = "http://127.0.0.1:8001"
        with TestClient(app, base_url=base) as client:
            self.assertEqual(client.get('/api/v1/history/legacy').status_code, 401)
            csrf = client.get('/api/v1/session/bootstrap').json()['csrf_token']
            response = client.post('/api/v1/session/login', headers={'Origin': base, 'X-CSRF-Token': csrf},
                json={'password': 'synthetic-legacy-history-password'})
            self.assertEqual(response.status_code, 200, response.text)
            first = client.get('/api/v1/history/legacy?page=1&page_size=1&patient_reference=personal-self')
            self.assertEqual(first.status_code, 200, first.text)
            item = first.json()['items'][0]
            self.assertEqual(item['legacy_id'], '1')
            detail = client.get('/api/v1/history/legacy/' + item['record_key'])
            self.assertEqual(detail.status_code, 200, detail.text)
            data = detail.json()
            self.assertEqual(data['models'][0]['detections'][0]['coordinates'], ['0','1','2','3'])
            self.assertEqual(data['models'][0]['detections'][0]['confidence'], '0.8')
            self.assertEqual(data['report_ids'], [])
            self.assertTrue(data['report_reference_present'])
            self.assertNotIn('C:/private', first.text + detail.text)
            second = client.get('/api/v1/history/legacy?page=2&page_size=1&patient_reference=personal-self').json()
            self.assertEqual(second['items'][0]['legacy_id'], '0')
            self.assertEqual(second['total'], 2)
            unfiltered = client.get('/api/v1/history/legacy?page_size=1').json()
            self.assertEqual(unfiltered['total'], 3)
            self.assertEqual(unfiltered['items'][0]['legacy_id'], 'other')
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
