"""Client review writes fenced for the entire SQLite transaction."""
from ..review_store import ReviewStore
from ..case_publication import publish_review_case
from ..draft_lifecycle import DraftLifecycle


class LeasedReview:
    def __init__(self, storage_dir, leases):
        self.storage_dir = storage_dir
        self.leases = leases

    def sync(self, identity, request):
        with self.leases.fenced_write(identity, request.epoch):
            store = ReviewStore(self.storage_dir, authorize=self.leases.authorizer(identity, request.epoch))
            return store.sync(identity.owner_id, request)

    def commit(self, identity, raw_version, request):
        with self.leases.fenced_write(identity, request.epoch):
            store = ReviewStore(self.storage_dir, authorize=self.leases.authorizer(identity, request.epoch))
            return store.commit(identity.owner_id, raw_version, expected_draft_revision=request.expected_draft_revision,
                                epoch=request.epoch, publish=publish_review_case)

    def discard(self, identity, raw_version, request):
        with self.leases.fenced_write(identity, request.epoch):
            store = DraftLifecycle(self.storage_dir, authorize=self.leases.authorizer(identity, request.epoch))
            return store.discard(identity.owner_id, raw_version, request)

    def restore(self, identity, raw_version, request):
        with self.leases.fenced_write(identity, request.epoch):
            store = DraftLifecycle(self.storage_dir, authorize=self.leases.authorizer(identity, request.epoch))
            return store.restore(identity.owner_id, raw_version, request)
