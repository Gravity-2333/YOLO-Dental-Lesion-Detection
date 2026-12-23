from typing import Literal
from pydantic import Field, SecretStr
from .common import Contract, ResourceId, UtcTime


class LoginRequest(Contract):
    password: SecretStr


class CsrfState(Contract):
    csrf_token: str


class SessionState(Contract):
    authenticated: bool
    expires_at: UtcTime | None = None
    absolute_expires_at: UtcTime | None = None


class LeaseRequest(Contract):
    tab_id: ResourceId


class LeaseHeartbeat(LeaseRequest):
    epoch: int = Field(ge=1)


class LeaseTakeover(LeaseRequest):
    confirmed: Literal[True]


class LeaseState(Contract):
    writable: bool
    epoch: int = Field(ge=0)
    expires_at: UtcTime | None = None
