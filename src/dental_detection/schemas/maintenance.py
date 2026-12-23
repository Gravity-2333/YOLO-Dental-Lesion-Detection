"""Read-only host maintenance state; no paths, secrets or control commands."""
from typing import Literal
from pydantic import Field
from .common import Contract


class MaintenanceStatus(Contract):
    active_operations: int = Field(ge=0)
    restart_required: bool
    maintenance_active: bool = False
    host_controls_only: Literal[True] = True
