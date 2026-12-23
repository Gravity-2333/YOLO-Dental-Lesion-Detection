"""EV20-only controlled inference barrier and real HTTP admission."""
from contextlib import contextmanager
import json
import os
import time
from unittest.mock import patch


@contextmanager
def busy_inference(root):
    from test_task_api import controlled_detection

    def detect(*args, **kwargs):
        (root.parent/'inference-blocked.json').write_text(json.dumps({'pid': os.getpid()}))
        deadline = time.monotonic() + 120
        while not (root.parent/'release-inference').exists():
            if time.monotonic() > deadline:
                raise TimeoutError('Synthetic inference barrier expired')
            time.sleep(.1)
        return controlled_detection(*args, **kwargs)

    with patch('src.dental_detection.services.task_pipeline.detect_model', side_effect=detect):
        yield


def admit(root, process, build):
    import httpx
    import psutil
    from test_task_api import PASSWORD
    from src.dental_detection.review_store import ReviewStore
    from src.dental_detection.config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
    # Verify the listening socket belongs to our exact child before sending credentials.
    assert any(c.status == 'LISTEN' and c.laddr.port == 8007
               for c in psutil.Process(process.pid).net_connections(kind='tcp'))
    base = 'http://127.0.0.1:8007'

    def check(response, status=200):
        assert response.status_code == status, (response.status_code, response.text[:500])
        return response.json()

    with ReviewStore(root).connection() as connection:
        patient = connection.execute('SELECT id FROM patients LIMIT 1').fetchone()[0]
    with httpx.Client(base_url=base, trust_env=False, timeout=10) as client:
        csrf = check(client.get('/api/v1/session/bootstrap'))['csrf_token']
        csrf = check(client.post('/api/v1/session/login', headers={'Origin': base, 'X-CSRF-Token': csrf},
            json={'password': PASSWORD}))['csrf_token']
        headers = {'Origin': base, 'X-CSRF-Token': csrf, 'X-Client-Build-ID': build['build_id'],
                   'X-API-Schema-SHA256': build['api_schema_sha256']}
        lease = check(client.post('/api/v1/edit-lease/acquire', headers=headers, json={'tab_id': 'ev20'}))
        headers.update({'X-Tab-ID': 'ev20', 'X-Lease-Epoch': str(lease['epoch'])})
        upload = check(client.post('/api/v1/uploads', headers=headers,
            files=[('files', ('synthetic.png', (root/'cases/assets/fixture.png').read_bytes(), 'image/png'))]))
        body = dict(patient_id=patient, model_ids=[MODEL_REGISTRY[DEFAULT_MODEL_NAME]['model_id']],
            device='cpu', auto_save=True, upload_ids=[upload['items'][0]['upload']['upload_id']])
        task = check(client.post('/api/v1/tasks', headers={**headers, 'Idempotency-Key': 'ev20-once'}, json=body), 202)['task_id']
        deadline = time.monotonic() + 30
        while not (root.parent/'inference-blocked.json').exists():
            if process.poll() is not None or time.monotonic() > deadline:
                raise TimeoutError('Inference did not reach barrier')
            time.sleep(.1)
        state = check(client.get('/api/v1/tasks/' + task))
        assert state['items'][0]['status'] == 'running'
        return task
