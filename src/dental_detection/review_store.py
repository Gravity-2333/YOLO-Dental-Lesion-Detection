"""Transactional review persistence; authorization and case publication are mandatory hooks."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

from .schemas.review import RawResult, DraftSyncRequest, DraftState, FormalResult
from .schemas.common import Page, PageQuery
from .schemas.review import ReviewRevision
from .workspace_maintenance import persistence_guard


class ReviewConflict(ValueError):
    pass


class ReviewNotFound(ValueError):
    pass


class ReviewNoChanges(ReviewConflict):
    pass


@dataclass(frozen=True)
class WriteContext:
    owner_id: str
    task_id: str
    raw_version: str
    epoch: int
    action: str


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


class ReviewStore:
    def __init__(self, root, *, authorize=None):
        self.database = Path(root).resolve() / "workspace/workspace.sqlite3"
        self.authorize = authorize

    @contextmanager
    def connection(self, write=False):
        with persistence_guard(write=write):
            connection = sqlite3.connect(self.database.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True, timeout=10)
            connection.row_factory = sqlite3.Row
            try:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                versions = [r[0] for r in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
                if versions not in ([1, 2, 3], [1, 2, 3, 4], [1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7], [1, 2, 3, 4, 5, 6, 7, 8], [1, 2, 3, 4, 5, 6, 7, 8, 9], list(range(1, 11)), list(range(1, 12)), list(range(1, 13)), list(range(1, 14))):
                    raise ReviewConflict("Review workspace version is not supported")
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            finally:
                connection.close()

    def _authorize(self, connection, owner, task, raw, epoch, action):
        if raw and action != "register_raw":
            original = self._raw(connection, owner, raw)
            from .case_lifecycle import require_case_writable
            require_case_writable(connection, owner, original["task_id"], original["image_id"])
        context = WriteContext(owner, task, raw, epoch, action)
        if self.authorize is None or self.authorize(connection, context) is not True:
            raise PermissionError("Review write authorization required")

    @staticmethod
    def _raw(connection, owner, raw_version):
        row = connection.execute("SELECT * FROM raw_results WHERE raw_version=? AND owner_user_id=?", (raw_version, owner)).fetchone()
        if row is None:
            raise ReviewNotFound("Raw result not found")
        return row

    def register_raw(self, owner, *, task_id, image_id, model_id, width, height, predictions):
        payload = dict(task_id=task_id, image_id=image_id, model_id=model_id, width=width, height=height, predictions=predictions)
        normalized = RawResult(raw_version="pending", **payload).model_dump(mode="json", exclude={"raw_version"})
        version = digest({"owner": owner, **normalized})
        raw = RawResult(raw_version=version, **normalized)
        ids = [p.raw_box_id for p in raw.predictions]
        if len(ids) != len(set(ids)) or any(p.x2 > width or p.y2 > height for p in raw.predictions):
            raise ValueError("Invalid original predictions")
        payload = raw.model_dump(mode="json")
        with self.connection(True) as connection:
            from .case_lifecycle import require_case_writable
            require_case_writable(connection, owner, task_id, image_id)
            self._authorize(connection, owner, task_id, version, 0, "register_raw")
            asset = connection.execute("SELECT * FROM image_assets WHERE id=? AND owner_user_id=? AND task_id=?", (image_id, owner, task_id)).fetchone()
            if asset is None or (asset["width"], asset["height"]) != (width, height):
                raise ReviewNotFound("Matching image asset not found")
            existing = connection.execute("SELECT raw_version FROM raw_results WHERE task_id=? AND image_id=? AND model_id=?", (task_id, image_id, model_id)).fetchone()
            if existing:
                if existing[0] != version:
                    raise ReviewConflict("Original predictions are immutable")
                return raw
            connection.execute("INSERT INTO raw_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (version, owner, asset["patient_id"], task_id, image_id, model_id, digest(payload), canonical(payload), now()))
        return raw

    def raw(self, owner, raw_version):
        with self.connection() as connection:
            return RawResult.model_validate_json(self._raw(connection, owner, raw_version)["payload_json"])

    def resolve(self, owner, task_id, image_id, model_id):
        with self.connection() as connection:
            row = connection.execute("""SELECT raw_version FROM raw_results
                WHERE owner_user_id=? AND task_id=? AND image_id=? AND model_id=?""",
                (owner, task_id, image_id, model_id)).fetchone()
            if row is None:
                raise ReviewNotFound("Raw result not found")
            return row[0]

    def formal(self, owner, raw_version):
        with self.connection() as connection:
            self._raw(connection, owner, raw_version)
            row = connection.execute("""SELECT r.payload_json FROM review_revisions r
                JOIN review_drafts d ON d.base_revision_id=r.revision_id
                AND d.raw_version=r.raw_version WHERE r.raw_version=?""", (raw_version,)).fetchone()
            if row is None:
                raise ReviewNotFound("Formal revision not found")
            return FormalResult.model_validate_json(row[0])

    def revisions(self, owner, raw_version, query: PageQuery):
        query = PageQuery.model_validate(query.model_dump())
        with self.connection() as connection:
            self._raw(connection, owner, raw_version)
            total = connection.execute("SELECT COUNT(*) FROM review_revisions WHERE raw_version=?", (raw_version,)).fetchone()[0]
            rows = connection.execute("""SELECT payload_json FROM review_revisions WHERE raw_version=?
                ORDER BY rowid DESC LIMIT ? OFFSET ?""",
                (raw_version, query.page_size, (query.page - 1) * query.page_size)).fetchall()
            return Page[ReviewRevision](items=[FormalResult.model_validate_json(row[0]).revision for row in rows],
                                        total=total, page=query.page, page_size=query.page_size)

    @staticmethod
    def _boxes(raw, request):
        originals = {p["raw_box_id"]: p for p in raw["predictions"]}
        references = []
        boxes = []
        for box in request.boxes:
            if box.rectangle.x2 > raw["width"] or box.rectangle.y2 > raw["height"]:
                raise ValueError("Review rectangle is outside the image")
            if box.source == "model":
                if box.raw_box_id not in originals or box.box_id != box.raw_box_id:
                    raise ValueError("Invalid original prediction reference")
                original_rectangle = {key: originals[box.raw_box_id][key] for key in ("x1", "y1", "x2", "y2")}
                if box.rectangle.model_dump() != original_rectangle and (
                        box.rectangle.x2 - box.rectangle.x1 < 2 or box.rectangle.y2 - box.rectangle.y1 < 2):
                    raise ValueError("Edited rectangle must have width and height of at least 2 pixels")
                references.append(box.raw_box_id)
            else:
                UUID(box.box_id)
            boxes.append(box.model_dump(mode="json"))
        if len(references) != len(set(references)) or set(references) != set(originals):
            raise ValueError("Original boxes must remain present, including exclusions")
        return sorted(boxes, key=lambda box: box["box_id"])

    @staticmethod
    def _draft(row):
        payload = json.loads(row["payload_json"])
        return DraftState(raw_version=row["raw_version"], base_revision_id=row["base_revision_id"],
                          draft_revision=row["draft_revision"], boxes=payload["boxes"],
                          all_confirmed=payload["all_confirmed"], updated_at=row["updated_at"])

    def draft(self, owner, raw_version):
        with self.connection() as connection:
            self._raw(connection, owner, raw_version)
            row = connection.execute("SELECT * FROM review_drafts WHERE raw_version=? AND state!='trashed'", (raw_version,)).fetchone()
            if row is None:
                raise ReviewNotFound("Draft not found")
            return self._draft(row)

    def sync(self, owner, request: DraftSyncRequest):
        # Revalidate even model instances supplied by internal callers.
        request = DraftSyncRequest.model_validate(request.model_dump())
        with self.connection(True) as connection:
            raw_row = self._raw(connection, owner, request.raw_version)
            self._authorize(connection, owner, raw_row["task_id"], request.raw_version, request.epoch, "sync")
            normalized_boxes = self._boxes(json.loads(raw_row["payload_json"]), request)
            if request.all_confirmed and not all(box["confirmed"] for box in normalized_boxes):
                raise ValueError("All boxes must be confirmed before confirming the result")
            boxes = canonical(dict(boxes=normalized_boxes, all_confirmed=request.all_confirmed))
            row = connection.execute("SELECT * FROM review_drafts WHERE raw_version=?", (request.raw_version,)).fetchone()
            actual = row["draft_revision"] if row else 0
            if actual != request.expected_draft_revision or (row and row["state"] == "trashed"):
                raise ReviewConflict("Draft revision changed")
            if row and row["payload_json"] == boxes:
                return self._draft(row)
            connection.execute("""INSERT INTO review_drafts VALUES (?, ?, NULL, ?, 'active', ?)
                ON CONFLICT(raw_version) DO UPDATE SET draft_revision=excluded.draft_revision,
                payload_json=excluded.payload_json, state='active', updated_at=excluded.updated_at""",
                               (request.raw_version, actual + 1, boxes, now()))
            row = connection.execute("SELECT * FROM review_drafts WHERE raw_version=?", (request.raw_version,)).fetchone()
            return self._draft(row)

    def commit(self, owner, raw_version, *, expected_draft_revision, epoch, publish):
        """publish must attach the case and invalidate derived references in this transaction."""
        with self.connection(True) as connection:
            raw_row = self._raw(connection, owner, raw_version)
            self._authorize(connection, owner, raw_row["task_id"], raw_version, epoch, "commit")
            draft = connection.execute("SELECT * FROM review_drafts WHERE raw_version=? AND state!='trashed'", (raw_version,)).fetchone()
            if draft is None or draft["draft_revision"] != expected_draft_revision:
                raise ReviewConflict("Draft revision changed")
            draft_payload = json.loads(draft["payload_json"])
            boxes = draft_payload["boxes"]
            originals = {p["raw_box_id"]: p for p in json.loads(raw_row["payload_json"])["predictions"]}
            modified = any(b["source"] == "manual" or not b["included"] or
                           b["category"] != originals[b["raw_box_id"]]["category"] or
                           b["rectangle"] != {k: originals[b["raw_box_id"]][k] for k in ("x1", "y1", "x2", "y2")}
                           for b in boxes)
            confirmed = draft_payload["all_confirmed"]
            status = "modified" if modified else ("confirmed" if confirmed else "unreviewed")
            content_hash = digest(dict(boxes=boxes, review_status=status, all_confirmed=confirmed))
            base = connection.execute("SELECT * FROM review_revisions WHERE revision_id=? AND raw_version=?", (draft["base_revision_id"], raw_version)).fetchone()
            if draft["base_revision_id"] and base is None:
                raise ReviewConflict("Draft base revision does not match the original result")
            if base is None and not modified and not confirmed and not any(box["confirmed"] for box in boxes):
                raise ReviewNoChanges("No review changes to commit")
            if base and base["content_sha256"] == content_hash:
                if connection.execute("SELECT 1 FROM schema_migrations WHERE version=9").fetchone():
                    connection.execute("DELETE FROM review_draft_recoveries WHERE raw_version=?", (raw_version,))
                connection.execute("UPDATE review_drafts SET state='submitted' WHERE raw_version=?", (raw_version,))
                return FormalResult.model_validate_json(base["payload_json"])
            result = FormalResult(revision=dict(revision_id=uuid4().hex, parent_revision_id=draft["base_revision_id"],
                raw_version=raw_version, review_status=status, all_confirmed=confirmed, created_at=now()), boxes=boxes)
            payload = result.model_dump(mode="json")
            connection.execute("INSERT INTO review_revisions VALUES (?, ?, ?, ?, ?, 'user', ?)",
                               (result.revision.revision_id, raw_version, draft["base_revision_id"], content_hash, canonical(payload), now()))
            if publish(connection, result) is not True:
                raise RuntimeError("Case publication did not complete")
            if connection.execute("SELECT 1 FROM schema_migrations WHERE version=9").fetchone():
                connection.execute("DELETE FROM review_draft_recoveries WHERE raw_version=?", (raw_version,))
            connection.execute("UPDATE review_drafts SET base_revision_id=?, state='submitted' WHERE raw_version=?",
                               (result.revision.revision_id, raw_version))
            return result
