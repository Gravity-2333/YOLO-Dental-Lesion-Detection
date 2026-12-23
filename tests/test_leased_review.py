from test_review_store import ReviewStoreTests
from src.dental_detection.edit_lease import EditLease, LeaseIdentity, LeaseConflict
from src.dental_detection.services.leased_review import LeasedReview
from src.dental_detection.case_schema import migrate_case_workspace
from src.dental_detection.schemas.review import ReviewCommitRequest
from src.dental_detection.session_store import SessionStore


class LeasedReviewTests(ReviewStoreTests):
    def test_bi49_session_logout_revokes_real_review_write(self):
        migrate_case_workspace(self.root)
        sessions = SessionStore()
        first, second = sessions.issue(self.owner), sessions.issue(self.owner)
        a = LeaseIdentity(first.session_id, self.owner, "one")
        b = LeaseIdentity(second.session_id, self.owner, "two")
        epoch = sessions.leases.acquire(a).epoch
        service = LeasedReview(self.root, sessions.leases)
        request = self.request().model_copy(update={"epoch": epoch})
        draft = service.sync(a, request)
        result = service.commit(a, self.raw.raw_version,
            ReviewCommitRequest(epoch=epoch, expected_draft_revision=draft.draft_revision))
        sessions.logout(first.token, first.csrf_token)
        with self.assertRaises(PermissionError):
            service.sync(a, self.request(draft.draft_revision).model_copy(update={"epoch": epoch}))
        replacement = sessions.leases.acquire(b)
        self.assertGreater(replacement.epoch, epoch)
        self.assertEqual(service.commit(b, self.raw.raw_version, ReviewCommitRequest(
            epoch=replacement.epoch, expected_draft_revision=draft.draft_revision)), result)

    def test_bi48_real_review_write_fenced_after_takeover(self):
        migrate_case_workspace(self.root)
        leases = EditLease(lambda session, owner: session in {"a", "b"} and owner == self.owner)
        a, b = LeaseIdentity("a", self.owner, "one"), LeaseIdentity("b", self.owner, "two")
        epoch = leases.acquire(a).epoch
        service = LeasedReview(self.root, leases)
        request = self.request().model_copy(update={"epoch": epoch})
        draft = service.sync(a, request)
        commit = ReviewCommitRequest(epoch=epoch, expected_draft_revision=draft.draft_revision)
        result = service.commit(a, self.raw.raw_version, commit)
        self.assertEqual(service.commit(a, self.raw.raw_version, commit), result)
        current = leases.takeover(b, confirmed=True)
        changed = self.request(draft.draft_revision).model_copy(update={"epoch": epoch})
        with self.assertRaises(LeaseConflict):
            service.sync(a, changed)
        self.assertEqual(self.store.draft(self.owner, self.raw.raw_version).draft_revision, draft.draft_revision)
        self.assertEqual(service.commit(b, self.raw.raw_version,
            commit.model_copy(update={"epoch": current.epoch})), result)
        with self.store.connection() as connection:
            self.assertEqual(connection.execute("SELECT revision_id FROM case_results").fetchone()[0], result.revision.revision_id)
