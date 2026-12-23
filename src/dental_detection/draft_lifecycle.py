"""Atomic discard/restore. No inference, publication, or implicit overwrite of new drafts."""
import json
from uuid import uuid4

from .review_store import ReviewStore, ReviewConflict, ReviewNotFound, canonical, now
from .schemas.review import DraftSyncRequest, FormalResult, ReviewCommitRequest
from .schemas.draft_lifecycle import DiscardedDraft, DraftRecoverySource, RestoredDraft, DraftRestoreRequest


class DraftRestoreBlocked(ReviewConflict):
    pass


class DraftLifecycle(ReviewStore):
    @staticmethod
    def _require_schema(connection):
        if not connection.execute("SELECT 1 FROM schema_migrations WHERE version=9").fetchone():
            raise ReviewConflict("Host must explicitly migrate the draft trash workspace")

    @staticmethod
    def _baseline(connection, raw, draft):
        if draft["base_revision_id"]:
            row = connection.execute("SELECT payload_json FROM review_revisions WHERE revision_id=? AND raw_version=?",
                                     (draft["base_revision_id"], raw["raw_version"])).fetchone()
            if row is None:
                raise ReviewConflict("Draft base revision does not match the original result")
            formal = FormalResult.model_validate_json(row[0])
            return canonical(dict(boxes=[box.model_dump(mode="json") for box in formal.boxes],
                                  all_confirmed=formal.revision.all_confirmed))
        original = json.loads(raw["payload_json"])
        boxes = [dict(source="model", box_id=p["raw_box_id"], raw_box_id=p["raw_box_id"],
                      category=p["category"], rectangle={k: p[k] for k in ("x1", "y1", "x2", "y2")},
                      included=True, confirmed=False) for p in original["predictions"]]
        return canonical(dict(boxes=sorted(boxes, key=lambda b: b["box_id"]), all_confirmed=False))

    def discarded(self, owner, raw_version):
        with self.connection() as connection:
            self._require_schema(connection)
            self._raw(connection, owner, raw_version)
            row = connection.execute("SELECT * FROM review_draft_trash WHERE raw_version=?", (raw_version,)).fetchone()
            if row is None:
                raise ReviewNotFound("Discarded draft not found")
            value = dict(row)
            value["updated_at"] = row["discarded_at"]
            return DiscardedDraft(snapshot_id=row["snapshot_id"], draft=self._draft(value))

    @staticmethod
    def _checked_draft(connection, raw_version, expected):
        row = connection.execute("SELECT * FROM review_drafts WHERE raw_version=?", (raw_version,)).fetchone()
        if row is None or row["state"] == "trashed" or row["draft_revision"] != expected:
            raise ReviewConflict("Draft revision changed")
        return row

    def discard(self, owner, raw_version, request):
        request = ReviewCommitRequest.model_validate(request.model_dump())
        with self.connection(True) as connection:
            self._require_schema(connection)
            raw = self._raw(connection, owner, raw_version)
            self._authorize(connection, owner, raw["task_id"], raw_version, request.epoch, "discard")
            draft = self._checked_draft(connection, raw_version, request.expected_draft_revision)
            if draft["state"] != "active":
                raise ReviewConflict("There is no active draft to discard")
            baseline = self._baseline(connection, raw, draft)
            connection.execute("""INSERT INTO review_draft_trash VALUES (?,?,?,?,?,?)
                ON CONFLICT(raw_version) DO UPDATE SET snapshot_id=excluded.snapshot_id,
                draft_revision=excluded.draft_revision, base_revision_id=excluded.base_revision_id,
                payload_json=excluded.payload_json, discarded_at=excluded.discarded_at""",
                (raw_version, uuid4().hex, draft["draft_revision"], draft["base_revision_id"], draft["payload_json"], now()))
            connection.execute("""UPDATE review_drafts SET draft_revision=draft_revision+1,
                payload_json=?,state='submitted',updated_at=? WHERE raw_version=?""", (baseline, now(), raw_version))
            connection.execute("DELETE FROM review_draft_recoveries WHERE raw_version=?", (raw_version,))
            return self._draft(connection.execute("SELECT * FROM review_drafts WHERE raw_version=?", (raw_version,)).fetchone())

    def recovery_source(self, owner, raw_version):
        with self.connection() as connection:
            self._require_schema(connection)
            self._raw(connection, owner, raw_version)
            return self._source(connection, raw_version)

    @staticmethod
    def _source(connection, raw_version):
        row = connection.execute("""SELECT r.*,d.base_revision_id FROM review_draft_recoveries r
            JOIN review_drafts d USING(raw_version) WHERE raw_version=? AND d.state='active'""", (raw_version,)).fetchone()
        if row is None:
            raise ReviewNotFound("Restored draft source not found")
        return DraftRecoverySource(raw_version=raw_version, snapshot_id=row["snapshot_id"], source_draft_revision=row["source_draft_revision"],
            source_base_revision_id=row["source_base_revision_id"], restored_at=row["restored_at"],
            from_older_version=row["source_base_revision_id"] != row["base_revision_id"])

    def restore(self, owner, raw_version, request):
        request = DraftRestoreRequest.model_validate(request.model_dump())
        with self.connection(True) as connection:
            self._require_schema(connection)
            raw = self._raw(connection, owner, raw_version)
            self._authorize(connection, owner, raw["task_id"], raw_version, request.epoch, "restore")
            draft = self._checked_draft(connection, raw_version, request.expected_draft_revision)
            if draft["payload_json"] != self._baseline(connection, raw, draft):
                raise DraftRestoreBlocked("Resolve the current draft before restoring discarded content")
            source = connection.execute("SELECT * FROM review_draft_trash WHERE raw_version=? AND snapshot_id=?",
                                        (raw_version, request.snapshot_id)).fetchone()
            if source is None:
                raise ReviewNotFound("Discarded draft not found")
            payload = json.loads(source["payload_json"])
            validated = DraftSyncRequest(raw_version=raw_version, epoch=request.epoch,
                expected_draft_revision=draft["draft_revision"], **payload)
            boxes = self._boxes(json.loads(raw["payload_json"]), validated)
            if validated.all_confirmed and not all(box["confirmed"] for box in boxes):
                raise ValueError("All boxes must be confirmed before confirming the result")
            connection.execute("""UPDATE review_drafts SET draft_revision=draft_revision+1,
                payload_json=?,state='active',updated_at=? WHERE raw_version=?""",
                (canonical(dict(boxes=boxes, all_confirmed=validated.all_confirmed)), now(), raw_version))
            connection.execute("""INSERT INTO review_draft_recoveries VALUES (?,?,?,?,?)
                ON CONFLICT(raw_version) DO UPDATE SET snapshot_id=excluded.snapshot_id,
                source_draft_revision=excluded.source_draft_revision,
                source_base_revision_id=excluded.source_base_revision_id,restored_at=excluded.restored_at""",
                (raw_version, source["snapshot_id"], source["draft_revision"], source["base_revision_id"], now()))
            connection.execute("DELETE FROM review_draft_trash WHERE raw_version=?", (raw_version,))
            current = connection.execute("SELECT * FROM review_drafts WHERE raw_version=?", (raw_version,)).fetchone()
            return RestoredDraft(draft=self._draft(current), source=self._source(connection, raw_version))
