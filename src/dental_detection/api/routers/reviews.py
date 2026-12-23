from fastapi import APIRouter, Depends, Query, Response
from ...schemas.common import PageQuery, Page, ResourceId
from ...schemas.review import DraftSyncRequest, ReviewCommitRequest, RawResult, DraftState, FormalResult, ReviewRevision
from ...schemas.draft_lifecycle import DiscardedDraft, DraftRecoverySource, RestoredDraft, DraftRestoreRequest
from ..dependencies import require_session, require_write, get_review_backend

router = APIRouter(prefix="/reviews/{task_id}/{image_id}/{model_id}", tags=["reviews"])
pending = {"x-implementation-status": "explicit-backend-required"}


@router.get("/visualization", response_class=Response, responses={200: {"content": {"image/png": {}}}})
def visualization(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
                  raw_version: ResourceId, categories: str = Query(max_length=100),
                  principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.visualization(principal, task_id, image_id, model_id, raw_version, categories)


@router.get("/raw", response_model=RawResult, openapi_extra=pending)
def raw(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
        principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.raw(principal, task_id, image_id, model_id)


@router.get("/formal", response_model=FormalResult, openapi_extra=pending)
def formal(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
           principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.formal(principal, task_id, image_id, model_id)


@router.get("/draft", response_model=DraftState, openapi_extra=pending)
def draft(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
          principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.draft(principal, task_id, image_id, model_id)


@router.put("/draft", response_model=DraftState, openapi_extra=pending)
def sync(body: DraftSyncRequest, task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
         principal=Depends(require_write), backend=Depends(get_review_backend)):
    return backend.sync(principal, task_id, image_id, model_id, body)


@router.post("/commit", response_model=FormalResult, openapi_extra=pending)
def commit(body: ReviewCommitRequest, task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
           principal=Depends(require_write), backend=Depends(get_review_backend)):
    return backend.commit(principal, task_id, image_id, model_id, body)


@router.get("/revisions", response_model=Page[ReviewRevision], openapi_extra=pending)
def revisions(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
              query: PageQuery = Depends(), principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.revisions(principal, task_id, image_id, model_id, query)


@router.get("/draft/discarded", response_model=DiscardedDraft)
def discarded(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
              principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.discarded(principal, task_id, image_id, model_id)


@router.get("/draft/recovery-source", response_model=DraftRecoverySource)
def recovery_source(task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
                    principal=Depends(require_session), backend=Depends(get_review_backend)):
    return backend.recovery_source(principal, task_id, image_id, model_id)


@router.post("/draft/discard", response_model=DraftState)
def discard(body: ReviewCommitRequest, task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
            principal=Depends(require_write), backend=Depends(get_review_backend)):
    return backend.discard(principal, task_id, image_id, model_id, body)


@router.post("/draft/restore", response_model=RestoredDraft)
def restore(body: DraftRestoreRequest, task_id: ResourceId, image_id: ResourceId, model_id: ResourceId,
            principal=Depends(require_write), backend=Depends(get_review_backend)):
    return backend.restore(principal, task_id, image_id, model_id, body)
