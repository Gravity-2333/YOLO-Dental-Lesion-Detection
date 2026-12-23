from fastapi import APIRouter, Depends
from ..dependencies import require_session
from ...schemas.maintenance import MaintenanceStatus
from ...workspace_maintenance import public_status

router = APIRouter(tags=["maintenance"])


@router.get("/maintenance/status", response_model=MaintenanceStatus)
def status(principal=Depends(require_session)):
    return MaintenanceStatus(**public_status())
