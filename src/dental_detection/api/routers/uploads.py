from typing import Annotated
from fastapi import APIRouter, Depends, File, UploadFile, Request
from ..dependencies import require_write
from ..errors import ApiError
from ...schemas.upload import UploadBatch

router = APIRouter()


@router.post("/uploads", response_model=UploadBatch,
             openapi_extra={"x-implementation-status": "explicit-upload-backend-required"})
def upload(request: Request, files: Annotated[list[UploadFile], File(min_length=1, max_length=50)],
           principal=Depends(require_write)):
    backend = request.app.state.upload_backend
    if backend is None:
        raise ApiError("capability_unavailable")
    return backend.create(principal, files)
