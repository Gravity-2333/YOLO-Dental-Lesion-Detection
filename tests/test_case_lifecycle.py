from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_review_store import ReviewStoreTests
from test_draft_lifecycle_api import (migrate_case_workspace, migrate_legacy_source_workspace,
    migrate_task_workspace, migrate_report_workspace, migrate_advice_workspace, migrate_draft_trash_workspace)
from src.dental_detection.case_trash_schema import migrate_case_trash_workspace
from src.dental_detection import case_trash_schema
from src.dental_detection.case_publication import publish_review_case
from src.dental_detection.case_lifecycle import CaseLifecycle
from src.dental_detection.api.app import create_app
from src.dental_detection.api.case_backend import CaseBackend
from src.dental_detection.api.review_backend import LeasedReviewBackend
from src.dental_detection.password_store import PasswordStore
from src.dental_detection.login_service import LoginService
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class CaseLifecycleTests(ReviewStoreTests):
    def setUp(self):
        super().setUp()
        for migrate in (migrate_case_workspace, migrate_legacy_source_workspace, migrate_task_workspace,
                        migrate_report_workspace, migrate_advice_workspace, migrate_draft_trash_workspace):
            migrate(self.root)

    def test_bi93_recycle_freezes_writes_and_restore_survives_backup(self):
        migrate_case_trash_workspace(self.root)
        self.assertFalse(migrate_case_trash_workspace(self.root).migrated)
        draft = self.store.sync(self.owner, self.request())
        formal = self.store.commit(self.owner, self.raw.raw_version, expected_draft_revision=draft.draft_revision,
                                   epoch=1, publish=publish_review_case)
        with self.store.connection() as c:
            saved = c.execute("SELECT case_id,created_at,patient_id FROM saved_cases").fetchone()
            case = saved['case_id']
            filters = dict(category='Caries', attention='high', date_from=saved['created_at'][:10],
                           date_to=saved['created_at'][:10], patient_id=saved['patient_id'], page_size=1)
        password = PasswordStore(self.root / 'security/password.json')
        password.initialize(self.owner, 'synthetic-case-recycle-password')
        login = LoginService(password)
        app = create_app(login_service=login, case_backend=CaseBackend(self.root, login.sessions.leases),
                         review_backend=LeasedReviewBackend(self.root, login.sessions.leases))
        base = 'http://127.0.0.1:8001'
        route = f'/api/v1/reviews/{self.raw.task_id}/{self.raw.image_id}/{self.raw.model_id}'
        path = f'/api/v1/cases/{case}/lifecycle'
        def check(response, status=200):
            self.assertEqual(response.status_code, status, response.text)
            return response.json()
        with TestClient(app, base_url=base, raise_server_exceptions=False) as client:
            pre = check(client.get('/api/v1/session/bootstrap'))['csrf_token']
            session = check(client.post('/api/v1/session/login', headers={'Origin':base, 'X-CSRF-Token':pre},
                json={'password':'synthetic-case-recycle-password'}))
            headers = {'Origin':base, 'X-CSRF-Token':session['csrf_token']}
            epoch = check(client.post('/api/v1/edit-lease/acquire', headers=headers, json={'tab_id':'case-tab'}))['epoch']
            headers.update({'X-Tab-ID':'case-tab', 'X-Lease-Epoch':str(epoch)})
            self.assertEqual(check(client.get(path))['revision'], 0)
            self.assertEqual(check(client.get('/api/v1/cases',params=filters))['total'], 1)
            recycled = check(client.post(path, headers=headers, json={'expected_revision':0,'trashed':True}))
            self.assertEqual(recycled['revision'], 1)
            self.assertEqual(check(client.get('/api/v1/cases'))['total'], 0)
            self.assertEqual(check(client.get('/api/v1/cases?trashed=true'))['items'][0]['case_id'], case)
            self.assertEqual(check(client.get('/api/v1/cases',params=filters))['total'], 0)
            self.assertEqual(check(client.get('/api/v1/cases',params={**filters,'trashed':True}))['items'][0]['case_id'], case)
            check(client.get(f'/api/v1/cases/{case}'))
            body = self.request(draft.draft_revision).model_dump(mode='json'); body['epoch']=epoch
            self.assertEqual(check(client.put(route+'/draft', headers=headers, json=body),409)['code'],'case_recycled')
            self.assertEqual(check(client.post(route+'/commit', headers=headers,
                json={'epoch':epoch,'expected_draft_revision':draft.draft_revision}),409)['code'],'case_recycled')
            self.assertEqual(check(client.post('/api/v1/cases', headers={**headers,'Idempotency-Key':'blocked-save'},
                json={'task_id':self.raw.task_id,'image_id':self.raw.image_id,'model_id':self.raw.model_id}),409)['code'],'case_recycled')
            archive = create_workspace_backup(str(self.root))
            with TemporaryDirectory() as temp:
                target=Path(temp)/'restored'
                restore_workspace_backup(archive,target,str(self.root),activate=False)
                self.assertEqual(CaseLifecycle(target,None).state(self.owner,case)['state'],'trashed')
            restored = check(client.post(path,headers=headers,json={'expected_revision':1,'trashed':False}))
            self.assertEqual(restored['revision'],2)
            check(client.post(path,headers=headers,json={'expected_revision':0,'trashed':True}),409)
            self.assertEqual(check(client.get('/api/v1/cases'))['total'],1)
            body['boxes'][0]['category']='Impacted'
            check(client.put(route+'/draft',headers=headers,json=body))
            # The new draft does not change the case's published category.
            self.assertEqual(check(client.get('/api/v1/cases',params=filters))['total'],1)
            self.assertEqual(check(client.get('/api/v1/cases',params={**filters,'category':'Impacted'}))['total'],0)
        self.assertEqual(self.store.raw(self.owner,self.raw.raw_version),self.raw)
        self.assertEqual(self.store.formal(self.owner,self.raw.raw_version),formal)

    def test_bi94_failed_case_recycle_migration_keeps_v9(self):
        def snapshot():
            with self.store.connection() as c:
                tables=[row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
                return ([tuple(row) for row in c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')],
                        {name:[tuple(row) for row in c.execute(f'SELECT * FROM "{name}"')] for name in tables})
        before=snapshot()
        with patch.object(case_trash_schema,'now',side_effect=RuntimeError('injected case recycle DDL failure')):
            with self.assertRaisesRegex(RuntimeError,'injected case recycle'):
                migrate_case_trash_workspace(self.root)
        self.assertEqual(snapshot(),before)
        self.assertEqual(self.store.raw(self.owner,self.raw.raw_version),self.raw)
