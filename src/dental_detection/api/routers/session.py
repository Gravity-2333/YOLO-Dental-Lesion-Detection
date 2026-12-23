from fastapi import APIRouter, Request, Response, Depends
from ...schemas.session import LoginRequest, CsrfState, SessionState
from ...login_service import LoginRateLimited, PreSessionInvalid, LoginFailed
from ...password_store import PasswordConfigurationError
from ..errors import ApiError, error_response

router = APIRouter(prefix="/session", tags=["session"])
SESSION_COOKIE = "dental_session"
PRE_COOKIE = "dental_pre_session"


def login_service(request: Request):
    service = request.app.state.login_service
    if service is None:
        raise ApiError("capability_unavailable")
    return service


def cookie(request, response, name, value, *, max_age):
    response.set_cookie(name, value, httponly=True, secure=request.app.state.config.secure_cookies,
                        samesite="strict", path="/api/v1", max_age=max_age)
    response.headers["Cache-Control"] = "no-store"


def limited(request, exc):
    response = error_response(request, "rate_limited")
    response.headers["Retry-After"] = str(exc.retry_after)
    return response


@router.get("/bootstrap", response_model=CsrfState)
def bootstrap(request: Request, response: Response, service=Depends(login_service)):
    try:
        csrf = service.sessions.csrf_for_session(request.cookies.get(SESSION_COOKIE))
        response.headers["Cache-Control"] = "no-store"
        return CsrfState(csrf_token=csrf)
    except PermissionError:
        pass
    try:
        token, csrf = service.bootstrap()
    except LoginRateLimited as exc:
        return limited(request, exc)
    cookie(request, response, PRE_COOKIE, token, max_age=300)
    return CsrfState(csrf_token=csrf)


@router.post("/login", response_model=CsrfState)
def login(body: LoginRequest, request: Request, response: Response, service=Depends(login_service)):
    try:
        issued = service.login(request.cookies.get(PRE_COOKIE), request.headers.get("X-CSRF-Token"),
            body.password.get_secret_value(), request.client.host if request.client else "unknown")
    except LoginRateLimited as exc:
        return limited(request, exc)
    except PreSessionInvalid as exc:
        raise ApiError("csrf_invalid") from exc
    except LoginFailed as exc:
        raise ApiError("authentication_failed") from exc
    except PasswordConfigurationError as exc:
        raise ApiError("capability_unavailable") from exc
    cookie(request, response, SESSION_COOKIE, issued.token, max_age=28800)
    response.delete_cookie(PRE_COOKIE, path="/api/v1", httponly=True, samesite="strict",
                           secure=request.app.state.config.secure_cookies)
    return CsrfState(csrf_token=issued.csrf_token)


def checked_session(request, service, *, write=False):
    token = request.cookies.get(SESSION_COOKIE)
    try:
        service.sessions.authenticate(token)
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc
    if write:
        try:
            service.sessions.check_write(token, request.headers.get("X-CSRF-Token"))
        except PermissionError as exc:
            raise ApiError("csrf_invalid") from exc
    return token


@router.get("", response_model=SessionState)
def state(request: Request, service=Depends(login_service)):
    try:
        return service.sessions.state(checked_session(request, service))
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc


@router.post("/refresh", response_model=SessionState)
def refresh(request: Request, service=Depends(login_service)):
    token = checked_session(request, service, write=True)
    try:
        return service.sessions.refresh(token, request.headers.get("X-CSRF-Token"))
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc


@router.post("/logout", response_model=SessionState)
def logout(request: Request, response: Response, service=Depends(login_service)):
    token = checked_session(request, service, write=True)
    try:
        service.sessions.logout(token, request.headers.get("X-CSRF-Token"))
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc
    response.delete_cookie(SESSION_COOKIE, path="/api/v1", httponly=True, samesite="strict",
                           secure=request.app.state.config.secure_cookies)
    return SessionState(authenticated=False)
