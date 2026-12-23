from typing import Annotated
from fastapi import APIRouter, Depends, Header, Request

from ..dependencies import require_session, require_write
from ..errors import ApiError
from ...schemas.advice import AdviceRequest, AdviceAccepted, AdviceDetail
from ...schemas.common import ResourceId, Page, PageQuery

router = APIRouter()


def backend(request: Request):
    value = request.app.state.advice_backend
    if value is None:
        raise ApiError("capability_unavailable")
    return value


@router.post("/advice", response_model=AdviceAccepted, status_code=202,
             openapi_extra={"x-implementation-status": "explicit-versioned-advice-backend-required"})
def submit(body: AdviceRequest, idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
           principal=Depends(require_write), service=Depends(backend)):
    return service.submit(principal, body, idempotency_key)


@router.get("/advice", response_model=Page[AdviceDetail],
            openapi_extra={"x-implementation-status": "explicit-versioned-advice-backend-required"})
def listing(query: PageQuery = Depends(), task_id: ResourceId | None = None, image_id: ResourceId | None = None,
            model_id: ResourceId | None = None, principal=Depends(require_session), service=Depends(backend)):
    return service.list(principal, query, task_id, image_id, model_id)


@router.get("/advice/{advice_id}", response_model=AdviceDetail,
            openapi_extra={"x-implementation-status": "explicit-versioned-advice-backend-required"})
def detail(advice_id: ResourceId, principal=Depends(require_session), service=Depends(backend)):
    return service.detail(principal, advice_id)
