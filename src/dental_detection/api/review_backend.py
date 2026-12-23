from typing import Protocol
import sqlite3
from pathlib import Path
from pydantic import ValidationError, TypeAdapter
from starlette.responses import Response
from PIL import Image
from ..services.asset_queries import AssetUnavailable
from ..services.detection_visualization import render_detection_visualization
from ..review_store import ReviewNotFound, ReviewConflict, ReviewNoChanges
from .errors import ApiError
from ..case_lifecycle import CaseRecycled
from .dependencies import Principal, WritePrincipal
from ..edit_lease import LeaseIdentity, LeaseConflict
from ..services.leased_review import LeasedReview
from ..draft_lifecycle import DraftLifecycle, DraftRestoreBlocked
from ..schemas.draft_lifecycle import DiscardedDraft, DraftRecoverySource, RestoredDraft, DraftRestoreRequest
from ..schemas.common import PageQuery, Page
from ..schemas.review import Category, DraftSyncRequest, ReviewCommitRequest, RawResult, DraftState, FormalResult, ReviewRevision


class ReviewBackend(Protocol):
    def visualization(self, principal: Principal, task_id: str, image_id: str, model_id: str, raw_version: str, categories: str) -> Response: ...
    def raw(self, principal: Principal, task_id: str, image_id: str, model_id: str) -> RawResult: ...
    def formal(self, principal: Principal, task_id: str, image_id: str, model_id: str) -> FormalResult: ...
    def draft(self, principal: Principal, task_id: str, image_id: str, model_id: str) -> DraftState: ...
    def sync(self, principal: Principal, task_id: str, image_id: str, model_id: str, body: DraftSyncRequest) -> DraftState: ...
    def commit(self, principal: Principal, task_id: str, image_id: str, model_id: str, body: ReviewCommitRequest) -> FormalResult: ...
    def revisions(self, principal: Principal, task_id: str, image_id: str, model_id: str, query: PageQuery) -> Page[ReviewRevision]: ...
    def discarded(self, principal: Principal, task_id: str, image_id: str, model_id: str) -> DiscardedDraft: ...
    def recovery_source(self, principal: Principal, task_id: str, image_id: str, model_id: str) -> DraftRecoverySource: ...
    def discard(self, principal: Principal, task_id: str, image_id: str, model_id: str, body: ReviewCommitRequest) -> DraftState: ...
    def restore(self, principal: Principal, task_id: str, image_id: str, model_id: str, body: DraftRestoreRequest) -> RestoredDraft: ...


class ReadOnlyReviewBackend:
    """Host-selected v3 store; sessions remain the responsibility of API dependencies."""
    def __init__(self, storage_dir):
        self.root = Path(storage_dir).resolve()
        self.store = DraftLifecycle(storage_dir)

    def visualization(self, principal, task_id, image_id, model_id, raw_version, categories):
        try:
            selected = TypeAdapter(list[Category]).validate_python(categories.split(",") if categories else [])
            if len(selected) > 3 or len(set(selected)) != len(selected):
                raise ValueError("Invalid category selection")
        except (ValidationError, ValueError) as exc:
            raise ApiError("validation_error") from exc
        try:
            if self.store.resolve(principal.owner_id, task_id, image_id, model_id) != raw_version:
                raise ApiError("revision_conflict")
            data = render_detection_visualization(self.root, principal.owner_id, task_id, image_id, model_id, raw_version, selected)
            return Response(data, media_type="image/png", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (AssetUnavailable, ReviewConflict, ValueError, KeyError, TypeError, sqlite3.Error, OSError, Image.DecompressionBombError) as exc:
            raise ApiError("capability_unavailable") from exc

    def _read(self, method, principal, task_id, image_id, model_id, *args):
        try:
            version = self.store.resolve(principal.owner_id, task_id, image_id, model_id)
            return getattr(self.store, method)(principal.owner_id, version, *args)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except (sqlite3.Error, ReviewConflict, ValidationError) as exc:
            raise ApiError("capability_unavailable") from exc

    def raw(self, principal, task_id, image_id, model_id):
        return self._read("raw", principal, task_id, image_id, model_id)

    def formal(self, principal, task_id, image_id, model_id):
        return self._read("formal", principal, task_id, image_id, model_id)

    def draft(self, principal, task_id, image_id, model_id):
        return self._read("draft", principal, task_id, image_id, model_id)

    def revisions(self, principal, task_id, image_id, model_id, query):
        return self._read("revisions", principal, task_id, image_id, model_id, query)

    def discarded(self, principal, task_id, image_id, model_id):
        return self._read("discarded", principal, task_id, image_id, model_id)

    def recovery_source(self, principal, task_id, image_id, model_id):
        return self._read("recovery_source", principal, task_id, image_id, model_id)

    def sync(self, principal, task_id, image_id, model_id, body):
        raise ApiError("capability_unavailable")

    def commit(self, principal, task_id, image_id, model_id, body):
        raise ApiError("capability_unavailable")

    def discard(self, principal, task_id, image_id, model_id, body):
        raise ApiError("capability_unavailable")

    def restore(self, principal, task_id, image_id, model_id, body):
        raise ApiError("capability_unavailable")


class LeasedReviewBackend(ReadOnlyReviewBackend):
    def __init__(self, storage_dir, leases):
        super().__init__(storage_dir)
        self.writer = LeasedReview(storage_dir, leases)

    def _write(self, action, principal, task_id, image_id, model_id, body):
        if not isinstance(principal, WritePrincipal) or principal.epoch != body.epoch:
            raise ApiError("lease_conflict")
        identity = LeaseIdentity(principal.session_id, principal.owner_id, principal.tab_id)
        try:
            version = self.store.resolve(principal.owner_id, task_id, image_id, model_id)
            if action == "sync":
                if version != body.raw_version:
                    raise ReviewConflict("Raw result context changed")
                return self.writer.sync(identity, body)
            if action not in {"commit", "discard", "restore"}:
                raise ApiError("capability_unavailable")
            return getattr(self.writer, action)(identity, version, body)
        except ReviewNotFound as exc:
            raise ApiError("resource_not_found") from exc
        except LeaseConflict as exc:
            raise ApiError("lease_conflict") from exc
        except DraftRestoreBlocked as exc:
            raise ApiError("draft_restore_blocked") from exc
        except ReviewNoChanges as exc:
            raise ApiError("review_no_changes") from exc
        except CaseRecycled as exc:
            raise ApiError("case_recycled") from exc
        except ReviewConflict as exc:
            raise ApiError("revision_conflict") from exc
        except PermissionError as exc:
            raise ApiError("authentication_required") from exc
        except (ValidationError, ValueError) as exc:
            raise ApiError("validation_error") from exc
        except sqlite3.Error as exc:
            raise ApiError("capability_unavailable") from exc

    def sync(self, principal, task_id, image_id, model_id, body):
        return self._write("sync", principal, task_id, image_id, model_id, body)

    def commit(self, principal, task_id, image_id, model_id, body):
        return self._write("commit", principal, task_id, image_id, model_id, body)

    def discard(self, principal, task_id, image_id, model_id, body):
        return self._write("discard", principal, task_id, image_id, model_id, body)

    def restore(self, principal, task_id, image_id, model_id, body):
        return self._write("restore", principal, task_id, image_id, model_id, body)
