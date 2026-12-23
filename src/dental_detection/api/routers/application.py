from fastapi import APIRouter, Depends, Request
from ...schemas.application import ApplicationMetadata
from ..dependencies import require_session

router = APIRouter(tags=["application"])


@router.get("/application", response_model=ApplicationMetadata)
def metadata(request: Request, principal=Depends(require_session)):
    build = request.app.state.frontend_build
    schema = request.app.state.api_schema_sha256
    return ApplicationMetadata(build_id=build.build_id if build else None,
        api_schema_sha256=schema, frontend_schema_sha256=build.schema_sha256 if build else None,
        mode=build.mode if build else "api-only",
        compatible=bool(build and build.mode == "application" and build.schema_sha256 == schema))
