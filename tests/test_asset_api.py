from fastapi.testclient import TestClient
import hashlib
from PIL import Image
from test_task_api import TaskApiTests, BASE
from src.dental_detection.api.runtime import api_runtime
from src.dental_detection.review_store import now


class AssetApiTests(TaskApiTests):
    def test_bi63_foreign_asset_not_found(self):
        stamp = now()
        with self.store.connection(True) as connection:
            connection.execute("INSERT INTO users VALUES ('foreign-owner','foreign-owner','foreign','owner',?,1)", (stamp,))
            connection.execute("""INSERT INTO patients(id,owner_user_id,display_name,created_at,updated_at)
                VALUES ('foreign-patient','foreign-owner','foreign',?,?)""", (stamp, stamp))
            connection.execute("""INSERT INTO detection_tasks(id,owner_user_id,patient_id,status,model_name,created_at)
                VALUES ('foreign-task','foreign-owner','foreign-patient','succeeded','fixture',?)""", (stamp,))
            connection.execute("""INSERT INTO image_assets
                (id,owner_user_id,patient_id,task_id,original_name,storage_key,mime_type,sha256,byte_size,
                 width,height,metadata_scrubbed,created_at,asset_role)
                SELECT 'foreign-image','foreign-owner','foreign-patient','foreign-task',original_name,storage_key,
                       mime_type,sha256,byte_size,width,height,metadata_scrubbed,created_at,asset_role
                FROM image_assets WHERE id=?""", (self.raw.image_id,))
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                response = client.get('/api/v1/assets/foreign-image')
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["code"], "resource_not_found")
                self.assertNotIn("fixture.png", response.text)

    def test_bi64_database_path_escape_refused(self):
        secret_dir = self.root.parent / (self.root.name + "-private")
        secret_dir.mkdir()
        self.addCleanup(secret_dir.rmdir)
        secret = secret_dir / "private.png"
        self.addCleanup(secret.unlink)
        with Image.new("RGB", (64, 64), "magenta") as image:
            image.save(secret)
        data = secret.read_bytes()
        with self.store.connection(True) as connection:
            connection.execute("UPDATE image_assets SET storage_key=?,byte_size=?,sha256=? WHERE id=?",
                               (f"../{secret_dir.name}/private.png", len(data), hashlib.sha256(data).hexdigest(), self.raw.image_id))
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                response = client.get('/api/v1/assets/' + self.raw.image_id)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("private-marker", response.text)
                self.assertNotIn(str(self.root), response.text)

    def test_bi65_modified_asset_digest_refused(self):
        path = self.root / "cases/assets/fixture.png"
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with api_runtime(self.root, passwords=self.passwords) as app:
            with TestClient(app, base_url=BASE) as client:
                self.login(client)
                response = client.get('/api/v1/assets/' + self.raw.image_id)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["code"], "capability_unavailable")
                self.assertNotIn(str(self.root), response.text)
