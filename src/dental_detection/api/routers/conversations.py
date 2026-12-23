from typing import Annotated
from fastapi import APIRouter, Depends, Header, Request, Query, Path

from ..dependencies import require_session, require_write
from ..errors import ApiError
from ...schemas.common import Page, PageQuery, ResourceId
from ...schemas.conversations import ConversationCreate, ConversationSummary, ConversationDetail
from ...schemas.conversations import LegacyConversationSummary, LegacyConversationDetail
from ...schemas.conversations import LegacyConversationRename, LegacyConversationRenamed
from ...schemas.conversations import ConversationLifecycleRequest, LegacyConversationLifecycleRequest, LegacyConversationLifecycleChanged
from ...schemas.conversations import ConversationRename, ConversationSend, ChatAccepted, ConversationBranch, ConversationRewrite, ConversationHistory

router = APIRouter()
state = {"x-implementation-status": "version-bound-chat"}


def backend(request: Request):
    value = request.app.state.conversation_backend
    if value is None:
        raise ApiError("capability_unavailable")
    return value


@router.post("/conversations", response_model=ConversationDetail, status_code=201, openapi_extra=state)
def create(body: ConversationCreate, idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
           principal=Depends(require_write), service=Depends(backend)):
    return service.create(principal, body, idempotency_key)


@router.get("/conversations", response_model=Page[ConversationSummary], openapi_extra=state)
def listing(query: PageQuery = Depends(), patient_id: ResourceId | None = None,
            keyword: str = Query(default="", max_length=200), trashed: bool = False,
            principal=Depends(require_session), service=Depends(backend)):
    return service.list(principal, query, patient_id, keyword, trashed)


@router.get("/conversations/legacy", response_model=Page[LegacyConversationSummary])
def legacy_listing(patient_id: ResourceId, query: PageQuery = Depends(), keyword: str = Query(default="", max_length=200), trashed: bool = False,
                   principal=Depends(require_session), service=Depends(backend)):
    return service.legacy_list(principal, patient_id, query, keyword, trashed)


@router.post("/conversations/legacy/{record_key}/lifecycle", response_model=LegacyConversationLifecycleChanged)
def legacy_lifecycle(record_key: ResourceId, patient_id: ResourceId, body: LegacyConversationLifecycleRequest,
                     idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                     principal=Depends(require_write), service=Depends(backend)):
    return service.lifecycle(principal, record_key, body, idempotency_key, patient_id)


@router.get("/conversations/legacy/{record_key}", response_model=LegacyConversationDetail)
def legacy_detail(record_key: ResourceId, patient_id: ResourceId,
                  principal=Depends(require_session), service=Depends(backend)):
    return service.legacy_detail(principal, patient_id, record_key)


@router.post("/conversations/legacy/{record_key}/title", response_model=LegacyConversationRenamed)
def legacy_rename(record_key: ResourceId, patient_id: ResourceId, body: LegacyConversationRename,
                  idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                  principal=Depends(require_write), service=Depends(backend)):
    return service.legacy_rename(principal, patient_id, record_key, body, idempotency_key)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail, openapi_extra=state)
def detail(conversation_id: ResourceId, principal=Depends(require_session), service=Depends(backend)):
    return service.detail(principal, conversation_id)


@router.post("/conversations/{conversation_id}/lifecycle", response_model=ConversationDetail)
def lifecycle(conversation_id: ResourceId, body: ConversationLifecycleRequest,
               idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
               principal=Depends(require_write), service=Depends(backend)):
    return service.lifecycle(principal, conversation_id, body, idempotency_key)


@router.post("/conversations/{conversation_id}/title", response_model=ConversationDetail)
def rename(conversation_id: ResourceId, body: ConversationRename,
           idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
           principal=Depends(require_write), service=Depends(backend)):
    return service.rename(principal, conversation_id, body, idempotency_key)


@router.post("/conversations/{conversation_id}/messages", response_model=ChatAccepted, status_code=202)
def send(conversation_id: ResourceId, body: ConversationSend,
         idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
         principal=Depends(require_write), service=Depends(backend)):
    return service.send(principal, conversation_id, body, idempotency_key)


@router.post("/conversations/{conversation_id}/generations/{generation_id}/cancel", response_model=ChatAccepted)
def cancel(conversation_id: ResourceId, generation_id: ResourceId,
           principal=Depends(require_write), service=Depends(backend)):
    return service.cancel(principal, conversation_id, generation_id)


@router.post("/conversations/{conversation_id}/branches", response_model=ConversationDetail, status_code=201)
def branch(conversation_id: ResourceId, body: ConversationBranch,
           idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
           principal=Depends(require_write), service=Depends(backend)):
    return service.branch(principal, conversation_id, body, idempotency_key)


@router.post("/conversations/{conversation_id}/rewrite", response_model=ChatAccepted, status_code=202)
def rewrite(conversation_id: ResourceId, body: ConversationRewrite,
            idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
            principal=Depends(require_write), service=Depends(backend)):
    return service.rewrite(principal, conversation_id, body, idempotency_key)


@router.get("/conversations/{conversation_id}/message-history/{revision}", response_model=ConversationHistory)
def history(conversation_id: ResourceId, revision: Annotated[int, Path(ge=0)],
            principal=Depends(require_session), service=Depends(backend)):
    return service.history(principal, conversation_id, revision)
