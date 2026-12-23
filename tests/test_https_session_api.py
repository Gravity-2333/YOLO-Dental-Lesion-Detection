import unittest
from fastapi.testclient import TestClient

from src.dental_detection.api.app import create_app
from src.dental_detection.api.config import ApiConfig
from src.dental_detection.login_service import LoginService
from test_session_api import PasswordFixture


class HttpsSessionApiTests(unittest.TestCase):
    def app(self):
        return create_app(ApiConfig(host='192.168.1.20', port=443, transport='lan-https',
                                    allowed_clients=('192.168.1.0/24',)),
                          login_service=LoginService(PasswordFixture()))

    def test_ac34_https_secure_login_refresh_logout(self):
        with TestClient(self.app(), base_url='https://192.168.1.20', client=('192.168.1.30', 50000)) as client:
            bootstrap = client.get('/api/v1/session/bootstrap')
            self.assertEqual(bootstrap.status_code, 200)
            self.assertIn('Secure', bootstrap.headers['set-cookie'])
            headers = {'Origin': 'https://192.168.1.20', 'X-CSRF-Token': bootstrap.json()['csrf_token']}
            login = client.post('/api/v1/session/login', json={'password': 'synthetic-test-password'}, headers=headers)
            self.assertEqual(login.status_code, 200)
            self.assertTrue(all('Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=strict' in cookie
                                for cookie in login.headers.get_list('set-cookie')))
            headers['X-CSRF-Token'] = login.json()['csrf_token']
            self.assertTrue(client.get('/api/v1/session').json()['authenticated'])
            self.assertEqual(client.post('/api/v1/session/refresh', headers=headers).status_code, 200)
            logout = client.post('/api/v1/session/logout', headers=headers)
            self.assertEqual(logout.status_code, 200)
            self.assertIn('Secure', logout.headers['set-cookie'])
            self.assertEqual(client.get('/api/v1/session').status_code, 401)

    def test_ac35_disallowed_peer_cannot_spoof_forwarded_source(self):
        with TestClient(self.app(), base_url='https://192.168.1.20', client=('192.168.2.30', 50000)) as client:
            response = client.get('/api/v1/session/bootstrap', headers={
                'X-Forwarded-For': '192.168.1.30', 'X-Forwarded-Proto': 'https',
                'Forwarded': 'for=192.168.1.30;proto=https;host=192.168.1.20'})
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()['code'], 'operation_forbidden')
            self.assertNotIn('set-cookie', response.headers)
