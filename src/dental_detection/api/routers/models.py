from fastapi import APIRouter, Depends, Request
from ..dependencies import require_session
from ..errors import ApiError
from ...schemas.models import ModelCatalog

router = APIRouter()


@router.get("/models", response_model=ModelCatalog,
            openapi_extra={"x-implementation-status": "explicit-model-catalog-required"})
def listing(request: Request, principal=Depends(require_session)):
    backend = request.app.state.model_backend
    if backend is None:
        raise ApiError("capability_unavailable")
    return backend.list(principal)
