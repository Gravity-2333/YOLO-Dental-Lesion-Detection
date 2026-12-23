from dataclasses import dataclass
from fastapi import Depends, Request, Header
from .errors import ApiError
from pydantic import TypeAdapter, ValidationError
from ..schemas.common import ResourceId
from ..edit_lease import LeaseIdentity, LeaseConflict


@dataclass(frozen=True)
class Principal:
    session_id: str
    owner_id: str


@dataclass(frozen=True)
class WritePrincipal(Principal):
    tab_id: str
    epoch: int


def require_session(request: Request) -> Principal:
    service = request.app.state.login_service
    if service is None:
        raise ApiError("authentication_required")
    try:
        session_id, owner_id = service.sessions.authenticate(request.cookies.get("dental_session"))
        return Principal(session_id, owner_id)
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc


def require_write(request: Request, principal: Principal = Depends(require_session),
                  csrf_header: str | None = Header(None, alias="X-CSRF-Token"),
                  tab_header: str | None = Header(None, alias="X-Tab-ID"),
                  epoch_header: str | None = Header(None, alias="X-Lease-Epoch")) -> WritePrincipal:
    service = request.app.state.login_service
    if service is None:
        raise ApiError("capability_unavailable")
    try:
        service.sessions.check_write(request.cookies.get("dental_session"), csrf_header)
    except PermissionError as exc:
        raise ApiError("csrf_invalid") from exc
    try:
        tab = TypeAdapter(ResourceId).validate_python(tab_header)
        epoch = int(epoch_header or "")
        if epoch < 1:
            raise ValueError("Invalid epoch")
    except (ValueError, ValidationError) as exc:
        raise ApiError("lease_conflict") from exc
    try:
        with service.sessions.leases.fenced_write(LeaseIdentity(principal.session_id, principal.owner_id, tab), epoch):
            return WritePrincipal(principal.session_id, principal.owner_id, tab, epoch)
    except LeaseConflict as exc:
        raise ApiError("lease_conflict") from exc
    except PermissionError as exc:
        raise ApiError("authentication_required") from exc


class UnavailableBackend:
    def __init__(self, cases=None, tasks=None, assets=None, reports=None):
        self.cases = cases
        self.tasks = tasks
        self.assets = assets
        self.reports = reports

    def case_detail(self, principal, case_id):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.detail(principal, case_id)

    def legacy_history(self, principal, query, key=None, patient_reference="", trashed=False):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.legacy_history(principal, query, key, patient_reference, trashed)

    def case_list(self, principal, query, patient_id, keyword="", trashed=False, filters=None):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.list(principal, query, patient_id, keyword, trashed, filters)

    def case_recycle_state(self, principal, case_id):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.recycle_state(principal, case_id)

    def case_recycle_change(self, principal, case_id, body):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.recycle_change(principal, case_id, body)

    def save_case(self, principal, body, key):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.save(principal, body, key)

    def asset(self, principal, asset_id):
        if self.assets is None:
            raise ApiError("capability_unavailable")
        return self.assets.get(principal, asset_id)

    def submit_detection(self, principal, request, idempotency_key):
        if self.tasks is None:
            raise ApiError("capability_unavailable")
        return self.tasks.submit(principal, request, idempotency_key)

    def redetect(self, principal, source, request, idempotency_key):
        if self.tasks is None:
            raise ApiError("capability_unavailable")
        return self.tasks.redetect(principal, source, request, idempotency_key)

    def task_detail(self, principal, task_id):
        if self.tasks is None:
            raise ApiError("capability_unavailable")
        return self.tasks.detail(principal, task_id)

    def task_list(self, principal, query, patient_id, trashed=False):
        if self.tasks is None:
            raise ApiError("capability_unavailable")
        return self.tasks.list(principal, query, patient_id, trashed)

    def cancel_task(self, principal, task_id):
        if self.tasks is None:
            raise ApiError("capability_unavailable")
        return self.tasks.cancel(principal, task_id)

    def submit_report(self, principal, request, idempotency_key):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.submit(principal, request, idempotency_key)

    def report_detail(self, principal, report_id):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.detail(principal, report_id)

    def submit_batch_report(self, principal, request, idempotency_key):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.submit_batch(principal, request, idempotency_key)

    def report_list(self, principal, query, trashed=False):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.list(principal, query, trashed)

    def report_download(self, principal, report_id):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.download(principal, report_id)

    def report_recycle_state(self, principal, report_id):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.recycle_state(principal, report_id)

    def report_recycle_change(self, principal, report_id, body):
        if self.reports is None:
            raise ApiError("capability_unavailable")
        return self.reports.recycle_change(principal, report_id, body)

    def history_recycle(self, principal, kind, resource_id, body=None):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.history_recycle(principal, kind, resource_id, body)

    def history_batch_preview(self, principal, kind, patient, trashed):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.history_batch_preview(principal, kind, patient, trashed)

    def history_batch(self, principal, body, key):
        if self.cases is None:
            raise ApiError("capability_unavailable")
        return self.cases.history_batch(principal, body, key)


def get_backend(request: Request) -> UnavailableBackend:
    return UnavailableBackend(request.app.state.case_backend, request.app.state.task_backend, request.app.state.asset_backend, request.app.state.report_backend)


def get_patient_backend(request: Request):
    backend = request.app.state.patient_backend
    if backend is None:
        raise ApiError("capability_unavailable")
    return backend


def get_review_backend(request: Request):
    backend = request.app.state.review_backend
    if backend is None:
        raise ApiError("capability_unavailable")
    return backend
