from fastapi import APIRouter, Depends, Request
from ...schemas.session import LeaseRequest, LeaseHeartbeat, LeaseTakeover, LeaseState
from ...schemas.common import ResourceId
from ...edit_lease import LeaseIdentity, LeaseConflict
from ..errors import ApiError
from .session import login_service, checked_session

router = APIRouter(prefix="/edit-lease", tags=["lease"])


def call(request, service, tab, action, *, epoch=None, confirmed=None):
    token = checked_session(request, service, write=action != "state")
    try:
        session, owner = service.sessions.authenticate(token)
        identity = LeaseIdentity(session, owner, tab)
        leases = service.sessions.leases
        if action == "takeover":
            return leases.takeover(identity, confirmed=confirmed)
        if epoch is not None:
            return getattr(leases, action)(identity, epoch)
        return getattr(leases, action)(identity)
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc
    except LeaseConflict as exc:
        raise ApiError("lease_conflict") from exc


@router.get("", response_model=LeaseState)
def state(tab_id: ResourceId, request: Request, service=Depends(login_service)):
    return call(request, service, tab_id, "state")


@router.post("/acquire", response_model=LeaseState)
def acquire(body: LeaseRequest, request: Request, service=Depends(login_service)):
    return call(request, service, body.tab_id, "acquire")


@router.post("/heartbeat", response_model=LeaseState)
def heartbeat(body: LeaseHeartbeat, request: Request, service=Depends(login_service)):
    return call(request, service, body.tab_id, "heartbeat", epoch=body.epoch)


@router.post("/release", response_model=LeaseState)
def release(body: LeaseHeartbeat, request: Request, service=Depends(login_service)):
    return call(request, service, body.tab_id, "release", epoch=body.epoch)


@router.post("/takeover", response_model=LeaseState)
def takeover(body: LeaseTakeover, request: Request, service=Depends(login_service)):
    return call(request, service, body.tab_id, "takeover", confirmed=body.confirmed)
