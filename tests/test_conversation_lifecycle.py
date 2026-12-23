import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from test_task_api import BASE
from test_versioned_conversations import VersionedConversationTests
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.conversation_store import save_conversation
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class ConversationLifecycleTests(VersionedConversationTests):
    def test_bi115_versioned_busy_recycle_readonly_backup_restore_and_late_write(self):
        with patch('src.dental_detection.services.conversation_generation.ConversationGeneration.claim', return_value=None):
            with api_runtime(self.root, passwords=self.passwords, settings_provider=self.ai_settings) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    created = self.create_context(client, headers, self.conversation_body())
                    endpoint = '/api/v1/conversations/' + created['conversation_id']
                    pending = client.post(endpoint + '/messages', headers={**headers, 'Idempotency-Key':'queued-chat'},
                        json=dict(expected_revision=0, message='synthetic saved question')).json()
                    busy = client.post(endpoint + '/lifecycle', headers={**headers, 'Idempotency-Key':'busy-recycle'},
                        json=dict(expected_revision=pending['revision'], expected_lifecycle_revision=0, trashed=True))
                    self.assertEqual(busy.status_code, 409, busy.text)
                    self.assertEqual(busy.json()['code'], 'conversation_in_progress')
                    client.post(endpoint + '/generations/' + pending['generation']['generation_id'] + '/cancel', headers=headers)
                    before = client.get(endpoint).json()
                    recycle = dict(expected_revision=before['revision'], expected_lifecycle_revision=0, trashed=True)
                    recycle_headers = {**headers,'Idempotency-Key':'recycle-chat'}
                    response = client.post(endpoint + '/lifecycle', headers=recycle_headers, json=recycle)
                    self.assertEqual(response.status_code, 200, response.text)
                    recycled = response.json()
                    self.assertEqual(recycled['lifecycle_state'], 'trashed')
                    self.assertEqual(recycled['revision'], before['revision'] + 1)
                    self.assertEqual(client.post(endpoint + '/lifecycle', headers=recycle_headers, json=recycle).json(), recycled)
                    file = app.state.conversation_backend.store._path(created['conversation_id'])
                    frozen = file.read_bytes()
                    attempts = [('/messages',dict(expected_revision=recycled['revision'],message='must not send')),
                        ('/title',dict(expected_revision=recycled['revision'],title='must not rename')),
                        ('/branches',dict(expected_revision=recycled['revision'],message_index=0)),
                        ('/rewrite',dict(expected_revision=recycled['revision'],message_index=0,operation='regenerate'))]
                    for suffix, body in attempts:
                        refused = client.post(endpoint + suffix, headers={**headers,'Idempotency-Key':'blocked-'+suffix},json=body)
                        self.assertEqual(refused.status_code, 409, refused.text)
                        self.assertEqual(refused.json()['code'], 'conversation_recycled')
                    self.assertEqual(file.read_bytes(), frozen)
                    self.assertEqual(client.get('/api/v1/conversations').json()['total'], 0)
                    self.assertEqual(client.get('/api/v1/conversations',params={'trashed':True}).json()['total'], 1)
                    self.assertEqual(client.get(endpoint).json()['messages'], before['messages'])
                    archive = create_workspace_backup(str(self.root))
                    restored = client.post(endpoint+'/lifecycle',headers={**headers,'Idempotency-Key':'restore-chat'},
                        json=dict(expected_revision=recycled['revision'],expected_lifecycle_revision=1,trashed=False)).json()
                    self.assertEqual(restored['lifecycle_state'], 'active')
                    self.assertEqual(restored['lifecycle_revision'], 2)
                    self.assertEqual(client.post(endpoint+'/lifecycle',headers=recycle_headers,json=recycle).status_code,409)
                    stale = client.post(endpoint+'/title',headers={**headers,'Idempotency-Key':'late-before-recycle'},
                        json=dict(expected_revision=before['revision'],title='late title'))
                    self.assertEqual(stale.status_code,409)
                    self.assertEqual(client.get(endpoint).json()['messages'], before['messages'])
        with TemporaryDirectory() as temporary:
            target=Path(temporary)/'restored'
            restore_workspace_backup(archive,target,str(self.root),activate=False)
            with api_runtime(target,passwords=self.passwords) as app:
                with TestClient(app,base_url=BASE) as client:
                    self.login(client)
                    detail=client.get(endpoint).json()
                    self.assertEqual(detail,recycled)
                    self.assertEqual(client.get('/api/v1/conversations',params={'trashed':True}).json()['total'],1)

    def test_bi116_legacy_recycle_failure_replay_backup_and_explicit_restore(self):
        path=save_conversation([dict(role='user',content='legacy saved message')],str(self.root),patient_id=self.patient,title='旧记录')
        original=path.read_bytes()
        params=dict(patient_id=self.patient)
        with api_runtime(self.root,passwords=self.passwords) as app:
            with TestClient(app,base_url=BASE) as client:
                headers=self.login(client)
                first=client.get('/api/v1/conversations/legacy',params=params).json()['items'][0]
                endpoint='/api/v1/conversations/legacy/'+first['record_key']+'/lifecycle'
                body=dict(expected_lifecycle_revision=0,trashed=True)
                original_headers={**headers,'Idempotency-Key':'legacy-recycle'}
                with patch('src.dental_detection.services.conversation_lifecycle.os.replace',side_effect=OSError('synthetic publish failure')):
                    self.assertEqual(client.post(endpoint,params=params,headers=original_headers,json=body).status_code,503)
                self.assertEqual(path.read_bytes(),original)
                response=client.post(endpoint,params=params,headers=original_headers,json=body)
                self.assertEqual(response.status_code,200,response.text)
                recycled=response.json()
                current=recycled['conversation']
                self.assertEqual(current['lifecycle_state'],'trashed')
                self.assertNotEqual(current['record_key'],first['record_key'])
                frozen=path.read_bytes()
                self.assertEqual(client.post(endpoint,params=params,headers=original_headers,json=body).json(),recycled)
                self.assertEqual(client.get('/api/v1/conversations/legacy',params=params).json()['total'],0)
                self.assertEqual(client.get('/api/v1/conversations/legacy',params={**params,'trashed':True}).json()['total'],1)
                refused=client.post('/api/v1/conversations/legacy/'+current['record_key']+'/title',params=params,
                    headers={**headers,'Idempotency-Key':'blocked-legacy-title'},json=dict(title='blocked'))
                self.assertEqual(refused.status_code,409,refused.text)
                self.assertEqual(refused.json()['code'],'conversation_recycled')
                self.assertEqual(path.read_bytes(),frozen)
                self.assertEqual(json.loads(frozen)['messages'],json.loads(original)['messages'])
                archive=create_workspace_backup(str(self.root))
                restore_endpoint='/api/v1/conversations/legacy/'+current['record_key']+'/lifecycle'
                restore_headers={**headers,'Idempotency-Key':'legacy-restore'}
                restore_body=dict(expected_lifecycle_revision=1,trashed=False)
                restored=client.post(restore_endpoint,params=params,headers=restore_headers,json=restore_body)
                self.assertEqual(restored.status_code,200,restored.text)
                self.assertEqual(restored.json()['conversation']['lifecycle_state'],'active')
                self.assertEqual(client.post(restore_endpoint,params=params,headers=restore_headers,json=restore_body).json(),restored.json())
                self.assertEqual(client.post(endpoint,params=params,headers=original_headers,json=body).status_code,409)
                self.assertEqual(json.loads(path.read_bytes())['messages'],json.loads(original)['messages'])
        with TemporaryDirectory() as temporary:
            target=Path(temporary)/'restored'
            restore_workspace_backup(archive,target,str(self.root),activate=False)
            self.assertEqual((target/path.relative_to(self.root)).read_bytes(),frozen)
            with api_runtime(target,passwords=self.passwords) as app:
                with TestClient(app,base_url=BASE) as client:
                    self.login(client)
                    detail=client.get('/api/v1/conversations/legacy/'+current['record_key'],params=params).json()
                    self.assertEqual(detail,current)
