import hashlib

from test_review_store import ReviewStoreTests
from src.dental_detection.host_control import HostControlService


class AssetAuditTests(ReviewStoreTests):
    def test_bi120_inventory_preserves_registered_and_unregistered_assets(self):
        orphan = self.root / 'cases/assets/interrupted.png'
        orphan.write_bytes(b'synthetic interrupted asset')

        def snapshot():
            return {path.relative_to(self.root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in self.root.rglob('*') if path.is_file()
                    and path.name not in {'workspace.sqlite3-wal', 'workspace.sqlite3-shm'}}

        with self.store.connection() as connection:
            logical_before = list(connection.iterdump())
        before = snapshot()
        service = HostControlService(self.root, owner_id=self.owner)
        result = service._execute({'action': 'asset-audit'}, 'synthetic-audit')
        self.assertEqual(result['counts'], dict(files=2, matched=1, unregistered=1,
            missing=0, digest_mismatch=0, unsafe_path=0, unreadable=0))
        self.assertTrue(result['read_only'])
        self.assertEqual(result['omitted'], 0)
        self.assertEqual(result['entries'], [dict(kind='unregistered',
            path='cases/assets/interrupted.png', bytes=orphan.stat().st_size,
            sha256=hashlib.sha256(orphan.read_bytes()).hexdigest())])
        self.assertEqual(snapshot(), before)
        with self.store.connection() as connection:
            self.assertEqual(list(connection.iterdump()), logical_before)
