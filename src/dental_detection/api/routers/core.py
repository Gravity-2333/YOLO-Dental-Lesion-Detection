from typing import Annotated
from fastapi import APIRouter, Depends, Header, Query
from starlette.responses import Response
from pydantic import ValidationError
from ...schemas.case_filters import CaseCategory, CaseAttention, CaseFilterQuery, CaseFilterOptions, FilterDay
from ...services.case_filters import filter_options
from ..errors import ApiError
from ...schemas.common import Health, ResourceId, Page, PageQuery
from ...schemas.detection import DetectionRequest, TaskAccepted, TaskDetail, RedetectionRequest
from ...schemas.reports import ReportRequest, ReportAccepted, ReportDetail, ReportLifecycleState, ReportLifecycleRequest
from ...schemas.batch_reports import BatchReportRequest
from ...schemas.history import LegacyHistorySummary, LegacyHistoryDetail, HistoryKind, HistoryLifecycleState, HistoryLifecycleRequest, HistoryBatchPreview, HistoryBatchRequest, HistoryBatchResult
from ...schemas.cases import CaseDetail, CaseSummary, SaveCaseRequest, CaseLifecycleState, CaseLifecycleRequest
from ..dependencies import require_session, require_write, get_backend

router = APIRouter()
pending = {"x-implementation-status": "dependency-pending"}


@router.post("/tasks/{task_id}/redetections", response_model=TaskAccepted, status_code=202)
def redetect(task_id: ResourceId, body: RedetectionRequest,
             idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
             principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.redetect(principal, task_id, body, idempotency_key)


@router.get("/history/legacy", response_model=Page[LegacyHistorySummary])
def legacy_history(query: PageQuery = Depends(), patient_reference: str = Query(default="", max_length=200), trashed: bool = False, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.legacy_history(principal, query, patient_reference=patient_reference, trashed=trashed)


@router.get("/history/{kind}/recycle-preview", response_model=HistoryBatchPreview)
def history_batch_preview(kind: HistoryKind, patient_reference: str = Query(min_length=1, max_length=200),
                          trashed: bool = True, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.history_batch_preview(principal, kind, patient_reference, trashed)


@router.get("/history/legacy/{record_key}", response_model=LegacyHistoryDetail)
def legacy_history_detail(record_key: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.legacy_history(principal, PageQuery(), record_key)


@router.get("/health", response_model=Health)
def health():
    return Health()


@router.get("/cases", response_model=Page[CaseSummary])
def case_list(query: PageQuery = Depends(), patient_id: ResourceId | None = None,
              keyword: str = Query(default="", max_length=200), trashed: bool = False,
              category: CaseCategory | None = None, attention: CaseAttention | None = None,
              date_from: FilterDay | None = None, date_to: FilterDay | None = None,
              principal=Depends(require_session), backend=Depends(get_backend)):
    try:
        filters = CaseFilterQuery(category=category, attention=attention, date_from=date_from, date_to=date_to)
    except ValidationError as exc:
        raise ApiError("validation_error") from exc
    return backend.case_list(principal, query, patient_id, keyword, trashed, filters)


@router.get("/cases/filter-options", response_model=CaseFilterOptions)
def case_filter_options(principal=Depends(require_session)):
    return filter_options()


@router.get("/cases/{case_id}", response_model=CaseDetail,
            openapi_extra={"x-implementation-status": "read-adapter-ready-auth-pending"})
def case_detail(case_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.case_detail(principal, case_id)


@router.post("/cases", response_model=CaseSummary)
def save_case(body: SaveCaseRequest,
              idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
              principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.save_case(principal, body, idempotency_key)


@router.get("/assets/{asset_id}", response_class=Response, responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}, "image/bmp": {}, "image/tiff": {}}}},
            openapi_extra={"x-implementation-status": "explicit-authorized-asset-backend-required"})
def asset(asset_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.asset(principal, asset_id)


@router.post("/tasks", response_model=TaskAccepted, status_code=202,
             openapi_extra={"x-implementation-status": "explicit-worker-backend-required"})
def detection(request: DetectionRequest,
              idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
              principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.submit_detection(principal, request, idempotency_key)


@router.get("/tasks", response_model=Page[TaskDetail],
            openapi_extra={"x-implementation-status": "explicit-worker-backend-required"})
def task_list(query: PageQuery = Depends(), patient_id: ResourceId | None = None, trashed: bool = False,
              principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.task_list(principal, query, patient_id, trashed)


@router.get("/tasks/{task_id}", response_model=TaskDetail,
            openapi_extra={"x-implementation-status": "explicit-worker-backend-required"})
def task_detail(task_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.task_detail(principal, task_id)


@router.post("/tasks/{task_id}/cancel", response_model=TaskDetail,
             openapi_extra={"x-implementation-status": "explicit-worker-backend-required"})
def task_cancel(task_id: ResourceId, principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.cancel_task(principal, task_id)


@router.post("/reports/batch", response_model=ReportAccepted, status_code=202,
             openapi_extra={"x-implementation-status": "explicit-v13-workspace-required"})
def batch_report(request: BatchReportRequest,
                 idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                 principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.submit_batch_report(principal, request, idempotency_key)


@router.post("/reports", response_model=ReportAccepted, status_code=202,
             openapi_extra={"x-implementation-status": "explicit-versioned-report-backend-required"})
def report(request: ReportRequest,
           idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
           principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.submit_report(principal, request, idempotency_key)


@router.get("/reports", response_model=Page[ReportDetail],
            openapi_extra={"x-implementation-status": "explicit-versioned-report-backend-required"})
def report_list(query: PageQuery = Depends(), trashed: bool = False, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.report_list(principal, query, trashed)


@router.get("/reports/{report_id}", response_model=ReportDetail,
            openapi_extra={"x-implementation-status": "explicit-versioned-report-backend-required"})
def report_detail(report_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.report_detail(principal, report_id)


@router.get("/reports/{report_id}/download", response_class=Response,
            responses={200: {"content": {"application/zip": {}, "image/png": {}, "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {}}}},
            openapi_extra={"x-implementation-status": "explicit-versioned-report-backend-required"})
def report_download(report_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.report_download(principal, report_id)


@router.get("/cases/{case_id}/lifecycle", response_model=CaseLifecycleState)
def case_recycle_state(case_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.case_recycle_state(principal, case_id)


@router.post("/cases/{case_id}/lifecycle", response_model=CaseLifecycleState)
def case_recycle_change(case_id: ResourceId, body: CaseLifecycleRequest,
                        principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.case_recycle_change(principal, case_id, body)


@router.get("/reports/{report_id}/lifecycle", response_model=ReportLifecycleState)
def report_recycle_state(report_id: ResourceId, principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.report_recycle_state(principal, report_id)


@router.post("/reports/{report_id}/lifecycle", response_model=ReportLifecycleState)
def report_recycle_change(report_id: ResourceId, body: ReportLifecycleRequest,
                          principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.report_recycle_change(principal, report_id, body)


@router.get("/history/{kind}/{resource_id}/lifecycle", response_model=HistoryLifecycleState)
def history_recycle_state(kind: HistoryKind, resource_id: ResourceId,
                          principal=Depends(require_session), backend=Depends(get_backend)):
    return backend.history_recycle(principal, kind, resource_id)


@router.post("/history/{kind}/{resource_id}/lifecycle", response_model=HistoryLifecycleState)
def history_recycle_change(kind: HistoryKind, resource_id: ResourceId, body: HistoryLifecycleRequest,
                           principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.history_recycle(principal, kind, resource_id, body)


@router.post("/history/recycle-batch", response_model=HistoryBatchResult)
def history_batch(body: HistoryBatchRequest,
                  idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
                  principal=Depends(require_write), backend=Depends(get_backend)):
    return backend.history_batch(principal, body, idempotency_key)
