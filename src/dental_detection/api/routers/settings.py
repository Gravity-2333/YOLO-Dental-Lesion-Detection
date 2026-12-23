from typing import Annotated
from fastapi import APIRouter, Depends, Header, Request
from ..dependencies import require_session, require_write
from ..errors import ApiError
from ...schemas.settings import SettingsDetail, SettingsUpdate

router = APIRouter(tags=["settings"])


def backend(request: Request):
    value = request.app.state.settings_backend
    if value is None:
        raise ApiError("capability_unavailable")
    return value


@router.get("/settings", response_model=SettingsDetail)
def detail(principal=Depends(require_session), service=Depends(backend)):
    return service.detail(principal)


@router.put("/settings", response_model=SettingsDetail)
def update(body: SettingsUpdate, idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
           principal=Depends(require_write), service=Depends(backend)):
    return service.update(principal, body, idempotency_key)
