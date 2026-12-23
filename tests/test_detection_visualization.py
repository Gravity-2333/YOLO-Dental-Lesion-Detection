import io
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from test_task_api import TaskApiTests, BASE, controlled_detection
from src.dental_detection.api.runtime import api_runtime


class DetectionVisualizationTests(TaskApiTests):
    def test_bi119_filter_uses_model_input_without_changing_raw_review_or_assets(self):
        def detected(*args):
            result = controlled_detection(*args)
            result['model_input'].paste((0, 0, 255), (0, 0, 64, 64))
            result['annotated'].paste((255, 0, 0), (0, 0, 64, 64))
            return result
        with patch('src.dental_detection.services.task_pipeline.detect_model', side_effect=detected):
            with api_runtime(self.root, passwords=self.passwords) as app:
                with TestClient(app, base_url=BASE) as client:
                    headers = self.login(client)
                    task = self.submit(client, headers, self.body([self.upload(client, headers)]))['task_id']
                    item = self.wait(client, task)['items'][0]
                    model = item['result_refs']['models'][0]
                    route = f'/api/v1/reviews/{task}/{item["image_id"]}/{model["model_id"]}'
                    raw = client.get(route+'/raw').json()
                    draft = client.get(route+'/draft').json()
                    boxes = draft['boxes']; boxes[0]['category'] = 'Impacted'
                    changed = client.put(route+'/draft', headers=headers, json=dict(raw_version=raw['raw_version'],
                        expected_draft_revision=draft['draft_revision'], epoch=int(headers['X-Lease-Epoch']), boxes=boxes))
                    self.assertEqual(changed.status_code, 200, changed.text)
                    formal = client.post(route+'/commit', headers=headers, json=dict(
                        expected_draft_revision=changed.json()['draft_revision'], epoch=int(headers['X-Lease-Epoch'])))
                    self.assertEqual(formal.status_code, 200, formal.text)
                    asset_ids = [item['image_id'], model['model_input_asset_id'], model['annotated_asset_id']]
                    assets = {key: client.get('/api/v1/assets/'+key).content for key in asset_ids}
                    with self.store.connection() as connection:
                        count = connection.execute('SELECT COUNT(*) FROM image_assets').fetchone()[0]
                    response = client.get(route+'/visualization', params=dict(raw_version=raw['raw_version'], categories='Caries'))
                    self.assertEqual(response.status_code, 200, response.text if response.status_code != 200 else '')
                    self.assertEqual(response.headers['content-type'], 'image/png')
                    self.assertEqual(response.headers['cache-control'], 'no-store')
                    with Image.open(io.BytesIO(response.content)) as visible:
                        self.assertNotEqual(visible.convert('RGB').tobytes(), bytes([0, 0, 255])*4096)
                    hidden = client.get(route+'/visualization', params=dict(raw_version=raw['raw_version'], categories=''))
                    self.assertEqual(hidden.status_code, 200)
                    with Image.open(io.BytesIO(hidden.content)) as image:
                        self.assertEqual(image.convert('RGB').tobytes(), bytes([0, 0, 255])*4096)
                    self.assertEqual(client.get(route+'/raw').json(), raw)
                    self.assertEqual(client.get(route+'/formal').json(), formal.json())
                    self.assertEqual({key: client.get('/api/v1/assets/'+key).content for key in asset_ids}, assets)
                    with self.store.connection() as connection:
                        self.assertEqual(connection.execute('SELECT COUNT(*) FROM image_assets').fetchone()[0], count)
