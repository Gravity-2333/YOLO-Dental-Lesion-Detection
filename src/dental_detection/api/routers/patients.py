from typing import Annotated
from fastapi import APIRouter, Depends, Header, Query
from ...schemas.common import Page, PageQuery, ResourceId
from ...schemas.patients import Patient, PatientWriteRequest, PatientUpdateRequest, PatientArchiveRequest
from ..dependencies import require_session, require_write, get_patient_backend

router = APIRouter(prefix="/patients", tags=["patients"])
pending = {"x-implementation-status": "read-adapter-ready-auth-pending"}


@router.get("", response_model=Page[Patient], openapi_extra=pending)
def patients(query: PageQuery = Depends(), include_archived: bool = False,
             keyword: str = Query(default="", max_length=200), principal=Depends(require_session),
             backend=Depends(get_patient_backend)):
    return backend.list(principal, query, include_archived, keyword)


@router.get("/{patient_id}", response_model=Patient, openapi_extra=pending)
def patient(patient_id: ResourceId, principal=Depends(require_session), backend=Depends(get_patient_backend)):
    return backend.detail(principal, patient_id)


@router.post("", response_model=Patient, status_code=201)
def create_patient(body: PatientWriteRequest, idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                   principal=Depends(require_write), backend=Depends(get_patient_backend)):
    return backend.write(principal, "create", body, idempotency_key)


@router.put("/{patient_id}", response_model=Patient)
def update_patient(patient_id: ResourceId, body: PatientUpdateRequest,
                   idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                   principal=Depends(require_write), backend=Depends(get_patient_backend)):
    return backend.write(principal, "update", body, idempotency_key, patient_id)


@router.post("/{patient_id}/archive", response_model=Patient)
def archive_patient(patient_id: ResourceId, body: PatientArchiveRequest,
                    idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                    principal=Depends(require_write), backend=Depends(get_patient_backend)):
    return backend.write(principal, "archive", body, idempotency_key, patient_id)
