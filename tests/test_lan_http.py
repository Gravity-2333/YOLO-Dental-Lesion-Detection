import unittest
from fastapi.testclient import TestClient
from src.dental_detection.api.app import create_app
from src.dental_detection.api.config import ApiConfig
from src.dental_detection.login_service import LoginService
from test_session_api import PasswordFixture


class LanHttpTests(unittest.TestCase):
    def app(self):
        return create_app(ApiConfig(host='192.168.1.20', port=8001, transport='lan-http',
            allowed_clients=('192.168.1.0/24',)), login_service=LoginService(PasswordFixture()))

    def test_ac36_http_login_write_and_logout(self):
        origin = 'http://192.168.1.20:8001'
        with TestClient(self.app(), base_url=origin, client=('192.168.1.30', 50000)) as client:
            pre = client.get('/api/v1/session/bootstrap')
            self.assertEqual(pre.status_code, 200)
            headers = {'Origin': origin, 'X-CSRF-Token': pre.json()['csrf_token']}
            logged = client.post('/api/v1/session/login', headers=headers,
                                 json={'password': 'synthetic-test-password'})
            self.assertEqual(logged.status_code, 200)
            for cookie in logged.headers.get_list('set-cookie'):
                self.assertNotIn('Secure', cookie)
                self.assertIn('HttpOnly', cookie)
                self.assertIn('SameSite=strict', cookie)
            headers['X-CSRF-Token'] = logged.json()['csrf_token']
            self.assertEqual(client.post('/api/v1/edit-lease/acquire', headers=headers,
                                         json={'tab_id': 'lan-http'}).status_code, 200)
            self.assertEqual(client.post('/api/v1/session/logout', headers=headers).status_code, 200)
            self.assertEqual(client.get('/api/v1/session').status_code, 401)

    def test_ac37_http_source_cannot_spoof_proxy(self):
        with TestClient(self.app(), base_url='http://192.168.1.20:8001',
                        client=('192.168.2.30', 50000)) as client:
            response = client.get('/api/v1/session/bootstrap', headers={'X-Forwarded-For': '192.168.1.30'})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn('set-cookie', response.headers)
