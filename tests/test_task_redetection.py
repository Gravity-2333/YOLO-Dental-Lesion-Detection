import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from test_task_api import TaskApiTests, BASE, controlled_detection
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.review_store import now
from src.dental_detection.services.asset_queries import AssetQueries, AssetUnavailable
from src.dental_detection.upload_store import UploadStore
from src.dental_detection.workspace_backup import create_workspace_backup, restore_workspace_backup


class TaskRedetectionTests(TaskApiTests):
    def test_bi117_cancelled_batch_rerun_keeps_review_and_replays_after_source_upload_expires(self):
        started, release = Event(), Event()
        calls=[]
        def detected(*args):
            calls.append(args)
            if len(calls)==1:
                started.set()
                if not release.wait(15): raise RuntimeError('synthetic gate timeout')
            result=controlled_detection(*args)
            result['annotated'].paste((255,0,0),(0,0,*result['annotated'].size))
            result['model_input'].paste((0,0,255),(0,0,*result['model_input'].size))
            return result
        with patch('src.dental_detection.services.task_pipeline.detect_model',side_effect=detected):
            with api_runtime(self.root,passwords=self.passwords) as app:
                with TestClient(app,base_url=BASE) as client:
                    headers=self.login(client)
                    uploads=[self.upload(client,headers),self.upload(client,headers)]
                    source=self.submit(client,headers,self.body(uploads),'source-batch')['task_id']
                    try:
                        self.assertTrue(started.wait(15))
                        first_cache = UploadStore(self.root).image_path(uploads[0])
                        self.assertTrue(first_cache.resolve().is_relative_to(self.root.resolve()))
                        first_cache.unlink()
                        self.assertEqual(client.post('/api/v1/tasks/'+source+'/cancel',headers=headers).status_code,200)
                    finally: release.set()
                    old=self.wait(client,source)
                    self.assertEqual(old['items'][0]['status'],'succeeded')
                    self.assertEqual(old['items'][1]['status'],'cancelled')
                    item=old['items'][0];model=item['result_refs']['models'][0]
                    route=f'/api/v1/reviews/{source}/{item["image_id"]}/{model["model_id"]}'
                    raw=client.get(route+'/raw').json()
                    draft=client.get(route+'/draft').json()
                    boxes=draft['boxes'];boxes[0]['category']='Impacted'
                    epoch=int(headers['X-Lease-Epoch'])
                    changed=client.put(route+'/draft',headers=headers,json=dict(raw_version=raw['raw_version'],
                        expected_draft_revision=draft['draft_revision'],epoch=epoch,boxes=boxes,all_confirmed=False))
                    self.assertEqual(changed.status_code,200,changed.text)
                    formal=client.post(route+'/commit',headers=headers,json=dict(expected_draft_revision=changed.json()['draft_revision'],epoch=epoch))
                    self.assertEqual(formal.status_code,200,formal.text)
                    self.assertEqual(formal.json()['revision']['review_status'],'modified')
                    saved_case=client.get('/api/v1/cases/'+item['result_refs']['case_id']).json()
                    old=client.get('/api/v1/tasks/'+source).json()
                    original_bytes=client.get('/api/v1/assets/'+item['image_id']).content
                    source_hash=hashlib.sha256(original_bytes).hexdigest()
                    body=dict(item_ordinals=[0,1],model_ids=self.models,device='cpu',conf=0.42,iou=0.6,use_clahe=True,auto_save=True)
                    rerun_route='/api/v1/tasks/'+source+'/redetections'
                    rerun_headers={**headers,'Idempotency-Key':'rerun-once'}
                    with patch('torch.cuda.is_available', return_value=False):
                        refused = client.post(rerun_route, headers=rerun_headers, json={**body, 'device': 'cuda'})
                    self.assertEqual(refused.status_code, 503)
                    self.assertEqual(refused.json()['code'], 'cuda_unavailable')
                    with patch.object(app.state.task_backend.writer.prepare, 'registry', {}):
                        refused = client.post(rerun_route, headers=rerun_headers, json=body)
                    self.assertEqual(refused.status_code, 503)
                    self.assertEqual(refused.json()['code'], 'model_unavailable')
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute("SELECT count(*) FROM task_controls").fetchone()[0], 1)
                        self.assertIsNone(connection.execute("SELECT 1 FROM idempotency_records WHERE action='redetect'").fetchone())
                    metadata = UploadStore(self.root).image_path(uploads[1]).with_suffix('.json')
                    original_metadata = metadata.read_bytes()
                    try:
                        metadata.write_text('[]', encoding='utf-8')
                        damaged = client.post(rerun_route, headers=rerun_headers, json=body)
                        self.assertEqual(damaged.status_code, 404, damaged.text)
                        self.assertEqual(damaged.json()['code'], 'resource_not_found')
                        self.assertEqual(damaged.json()['details'], {'unavailable_ordinals': '1'})
                        with patch.object(AssetQueries, 'open', side_effect=AssetUnavailable('private host path')):
                            mixed = client.post(rerun_route, headers=rerun_headers, json={**body, 'item_ordinals': [1, 0]})
                        self.assertEqual(mixed.status_code, 503, mixed.text)
                        self.assertEqual(mixed.json()['code'], 'capability_unavailable')
                        self.assertEqual(mixed.json()['details'], {'unavailable_ordinals': '1,0'})
                        self.assertNotIn('private host path', mixed.text)
                    finally:
                        metadata.write_bytes(original_metadata)
                    with patch.object(UploadStore, 'get', side_effect=PermissionError('synthetic read failure')):
                        unavailable = client.post(rerun_route, headers=rerun_headers, json=body)
                    self.assertEqual(unavailable.status_code, 503, unavailable.text)
                    self.assertEqual(unavailable.json()['code'], 'capability_unavailable')
                    self.assertEqual(unavailable.json()['details'], {'unavailable_ordinals': '1'})
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute("SELECT count(*) FROM task_controls").fetchone()[0], 1)
                        self.assertIsNone(connection.execute("SELECT 1 FROM idempotency_records WHERE action='redetect'").fetchone())
                    accepted=client.post(rerun_route,headers=rerun_headers,json=body)
                    self.assertEqual(accepted.status_code,202,accepted.text)
                    task=accepted.json()['task_id'];self.assertNotEqual(task,source)
                    self.assertEqual(client.post(rerun_route,headers=rerun_headers,json=body).json(),accepted.json())
                    final=self.wait(client,task)
                    self.assertEqual(final['status'],'succeeded',final)
                    self.assertEqual(final['redetection_source'],dict(task_id=source,item_ordinals=[0,1]))
                    self.assertEqual(final['parameters']['conf'],0.42)
                    self.assertTrue(final['parameters']['use_clahe'])
                    self.assertEqual(len(calls),6)
                    for fresh in final['items']:
                        self.assertNotEqual(fresh['image_id'],item['image_id'])
                        self.assertEqual(fresh['persistence_status'],'saved')
                        self.assertNotEqual(fresh['result_refs']['case_id'],item['result_refs']['case_id'])
                        pixels=client.get('/api/v1/assets/'+fresh['image_id']).content
                        self.assertEqual(hashlib.sha256(pixels).hexdigest(),source_hash)
                    self.assertEqual(client.get(route+'/formal').json(),formal.json())
                    self.assertEqual(client.get(route+'/raw').json(),raw)
                    self.assertEqual(client.get('/api/v1/cases/'+item['result_refs']['case_id']).json(),saved_case)
                    self.assertEqual(client.get('/api/v1/tasks/'+source).json(),old)
                    # The new task has its own originals; replay no longer needs
                    # the unprocessed source's temporary input.
                    expired=UploadStore(self.root).image_path(uploads[1])
                    self.assertTrue(expired.resolve().is_relative_to(self.root.resolve()))
                    expired.unlink()
                    self.assertEqual(client.post(rerun_route,headers=rerun_headers,json=body).json(),accepted.json())
                    self.assertEqual(len(calls),6)
                    self.assertNotIn(str(self.root),str(final))
                    missing=client.post(rerun_route,headers={**headers,'Idempotency-Key':'expired-temporary'},
                        json={**body,'item_ordinals':[1]})
                    self.assertEqual(missing.status_code,404,missing.text)
                    self.assertEqual(missing.json()['code'],'resource_not_found')

                    def cancel_before_second(parent, ordinals, key):
                        entered, resume = Event(), Event()
                        def wait_for_cancel(*args):
                            entered.set()
                            if not resume.wait(15):
                                raise RuntimeError('Synthetic cancellation timed out')
                            return controlled_detection(*args)
                        with patch('src.dental_detection.services.task_pipeline.detect_model', side_effect=wait_for_cancel):
                            response = client.post(f'/api/v1/tasks/{parent}/redetections',
                                headers={**headers, 'Idempotency-Key': key},
                                json={**body, 'item_ordinals': ordinals, 'model_ids': self.models[:1]})
                            self.assertEqual(response.status_code, 202, response.text)
                            batch = response.json()['task_id']
                            try:
                                self.assertTrue(entered.wait(15))
                                self.assertEqual(client.post(f'/api/v1/tasks/{batch}/cancel', headers=headers).status_code, 200)
                            finally:
                                resume.set()
                            cancelled = self.wait(client, batch)
                            self.assertEqual([entry['status'] for entry in cancelled['items']], ['succeeded', 'cancelled'])
                            self.assertIsNone(cancelled['items'][1]['image_id'])
                            return batch

                    reordered = cancel_before_second(task, [1, 0], 'cancel-reordered')
                    interrupted_again = cancel_before_second(reordered, [0, 1], 'cancel-inherited')
                    url = f'/api/v1/tasks/{interrupted_again}/redetections'
                    final_headers = {**headers, 'Idempotency-Key': 'retry-unprocessed-original'}
                    selection = {**body, 'item_ordinals': [1], 'model_ids': self.models[:1]}
                    last = client.post(url, headers=final_headers, json=selection)
                    self.assertEqual(last.status_code, 202, last.text)
                    self.assertEqual(client.post(url, headers=final_headers, json=selection).json(), last.json())
                    recovered = self.wait(client, last.json()['task_id'])
                    self.assertEqual(recovered['status'], 'succeeded')
                    self.assertEqual(recovered['redetection_source'], {'task_id':interrupted_again, 'item_ordinals':[1]})
                    new_id = recovered['items'][0]['image_id']
                    self.assertNotEqual(new_id, final['items'][0]['image_id'])
                    self.assertEqual(client.get('/api/v1/assets/'+new_id).content, original_bytes)
                    self.assertEqual(client.get(route+'/formal').json(),formal.json())
            archive=create_workspace_backup(str(self.root))
            with TemporaryDirectory() as temporary:
                target=Path(temporary)/'restored'
                restore_workspace_backup(archive,target,str(self.root),activate=False)
                with api_runtime(target,passwords=self.passwords) as app:
                    with TestClient(app,base_url=BASE) as client:
                        self.login(client)
                        self.assertEqual(client.get('/api/v1/tasks/'+task).json(),final)
                        self.assertEqual(client.get('/api/v1/tasks/'+recovered['task_id']).json(),recovered)
                        self.assertEqual(client.get(route+'/formal').json(),formal.json())
                        self.assertEqual(hashlib.sha256(client.get('/api/v1/assets/'+item['image_id']).content).hexdigest(),source_hash)

    def test_bi118_foreign_source_task_cannot_be_redetected_or_publish_a_receipt(self):
        stamp=now()
        with self.store.connection(True) as connection:
            connection.execute("INSERT INTO users VALUES ('foreign-owner','foreign-owner','foreign','owner',?,1)",(stamp,))
            connection.execute("INSERT INTO patients(id,owner_user_id,display_name,created_at,updated_at) VALUES ('foreign-patient','foreign-owner','foreign',?,?)",(stamp,stamp))
            connection.execute("INSERT INTO detection_tasks(id,owner_user_id,patient_id,status,model_name,created_at) VALUES ('foreign-task','foreign-owner','foreign-patient','succeeded','fixture',?)",(stamp,))
        with api_runtime(self.root,passwords=self.passwords) as app:
            with TestClient(app,base_url=BASE) as client:
                headers=self.login(client)
                with self.store.connection() as connection:
                    before=[connection.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('detection_tasks','task_controls','task_items','idempotency_records')]
                with patch('src.dental_detection.services.task_preparation.TaskPreparation.__call__',side_effect=AssertionError('Must not prepare foreign source')) as prepare:
                    response=client.post('/api/v1/tasks/foreign-task/redetections',headers={**headers,'Idempotency-Key':'foreign-rerun'},
                        json=dict(item_ordinals=[0],model_ids=self.models,device='cpu'))
                    self.assertEqual(response.status_code,404,response.text)
                    self.assertEqual(response.json()['code'],'resource_not_found')
                    self.assertNotIn('foreign',response.text)
                    prepare.assert_not_called()
                with self.store.connection() as connection:
                    self.assertEqual([connection.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('detection_tasks','task_controls','task_items','idempotency_records')],before)
