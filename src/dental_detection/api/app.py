from uuid import uuid4
from hashlib import sha256
from fastapi import FastAPI, Request
from .errors import register_handlers, error_response
from .routers.core import router
from ..schemas.errors import ErrorResponse
from .config import ApiConfig
from .transport import request_allowed
from .routers.patients import router as patients_router
from .patient_backend import PatientBackend
from .review_backend import ReviewBackend, LeasedReviewBackend
from .routers.reviews import router as reviews_router
from .case_backend import CaseBackend
from .routers.session import router as session_router
from .routers.lease import router as lease_router
from ..login_service import LoginService
from .task_backend import TaskBackend
from .upload_backend import UploadBackend
from .upload_limit import UploadBodyLimit
from .routers.uploads import router as uploads_router
from .asset_backend import AssetBackend
from .report_backend import ReportBackend
from .advice_backend import AdviceBackend
from .routers.advice import router as advice_router
from .conversation_backend import ConversationBackend
from .routers.conversations import router as conversations_router
from .model_backend import ModelBackend
from .routers.models import router as models_router
from .routers.application import router as application_router
from .routers.maintenance import router as maintenance_router
from .settings_backend import SettingsBackend
from .routers.settings import router as settings_router
from .frontend import load_frontend, install_frontend_routes, document_build_headers, BUILD_EXEMPT_WRITES
from .schema_identity import schema_bytes


def create_app(config: ApiConfig | None = None, *, patient_backend: PatientBackend | None = None,
               review_backend: ReviewBackend | None = None, case_backend: CaseBackend | None = None,
               login_service: LoginService | None = None, task_backend: TaskBackend | None = None,
               upload_backend: UploadBackend | None = None, asset_backend: AssetBackend | None = None,
               report_backend: ReportBackend | None = None, advice_backend: AdviceBackend | None = None,
               conversation_backend: ConversationBackend | None = None, model_backend: ModelBackend | None = None,
               settings_backend: SettingsBackend | None = None) -> FastAPI:
    if isinstance(review_backend, LeasedReviewBackend) and (
            login_service is None or review_backend.writer.leases is not login_service.sessions.leases):
        raise ValueError("Writable review backend must share the authenticated session lease manager")
    if patient_backend is not None and patient_backend.writer is not None and (
            login_service is None or patient_backend.writer.leases is not login_service.sessions.leases):
        raise ValueError("Writable patient backend must share the authenticated session lease manager")
    if case_backend is not None and case_backend.writer is not None and (
            login_service is None or case_backend.writer.leases is not login_service.sessions.leases):
        raise ValueError("Writable case backend must share the authenticated session lease manager")
    if task_backend is not None and (
            login_service is None or task_backend.writer.leases is not login_service.sessions.leases):
        raise ValueError("Task backend must share the authenticated session lease manager")
    if upload_backend is not None and (login_service is None or upload_backend.leases is not login_service.sessions.leases):
        raise ValueError("Upload backend must share the authenticated session lease manager")
    if report_backend is not None and (login_service is None or report_backend.leases is not login_service.sessions.leases):
        raise ValueError("Report backend must share the authenticated session lease manager")
    if advice_backend is not None and (login_service is None or advice_backend.leases is not login_service.sessions.leases):
        raise ValueError("Advice backend must share the authenticated session lease manager")
    if conversation_backend is not None and (login_service is None or conversation_backend.leases is not login_service.sessions.leases):
        raise ValueError("Conversation backend must share the authenticated session lease manager")
    if settings_backend is not None and (login_service is None or settings_backend.leases is not login_service.sessions.leases):
        raise ValueError("Settings backend must share the authenticated session lease manager")
    app = FastAPI(title="Dental Detection API", version="0.1.0",
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config or ApiConfig()
    if app.state.config.transport in ('lan-http', 'lan-https') and login_service is None:
        raise ValueError('LAN requires configured session authentication')
    if app.state.config.frontend_dist and login_service is None:
        raise ValueError("Frontend host requires configured session authentication")
    app.state.patient_backend = patient_backend
    app.state.review_backend = review_backend
    app.state.case_backend = case_backend
    app.state.task_backend = task_backend
    app.state.upload_backend = upload_backend
    app.state.asset_backend = asset_backend
    app.state.report_backend = report_backend
    app.state.settings_backend = settings_backend
    app.state.advice_backend = advice_backend
    app.state.conversation_backend = conversation_backend
    app.state.model_backend = model_backend
    app.state.login_service = login_service
    register_handlers(app)

    @app.middleware("http")
    async def request_identifier(request: Request, call_next):
        request.state.request_id = uuid4().hex
        if login_service is not None:
            config = app.state.config
            invalid = not request_allowed(request, config)
            if invalid:
                response = error_response(request, "operation_forbidden")
            else:
                build = app.state.frontend_build
                protected = request.method not in {"GET", "HEAD", "OPTIONS"} and request.url.path.startswith("/api/v1/") and request.url.path not in BUILD_EXEMPT_WRITES
                mismatch = None
                if build is not None and protected:
                    try:
                        login_service.sessions.authenticate(request.cookies.get("dental_session"))
                    except PermissionError:
                        mismatch = "authentication_required"
                    if mismatch is None:
                        if build.mode != "application" or build.schema_sha256 != app.state.api_schema_sha256:
                            mismatch = "frontend_unavailable"
                        elif (len(request.headers.getlist("X-Client-Build-ID")) != 1 or len(request.headers.getlist("X-API-Schema-SHA256")) != 1
                                or request.headers.get("X-Client-Build-ID") != build.build_id or request.headers.get("X-API-Schema-SHA256") != app.state.api_schema_sha256):
                            mismatch = "client_version_mismatch"
                response = error_response(request, mismatch) if mismatch else await call_next(request)
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    responses = {
        code: {"model": ErrorResponse} for code in
        (401, 403, 404, 409, 413, 422, 429, 500, 503)
    }
    for group in (router, patients_router, reviews_router, session_router, lease_router, uploads_router, advice_router, conversations_router, models_router, application_router, maintenance_router, settings_router):
        app.include_router(group, prefix="/api/v1", responses=responses)
    schema = app.openapi()
    document_build_headers(schema)
    app.state.api_schema_sha256 = sha256(schema_bytes(schema)).hexdigest()
    app.state.frontend_build = load_frontend(app.state.config.frontend_dist) if app.state.config.frontend_dist else None
    if app.state.frontend_build is not None:
        install_frontend_routes(app)
    app.add_middleware(UploadBodyLimit)
    return app
