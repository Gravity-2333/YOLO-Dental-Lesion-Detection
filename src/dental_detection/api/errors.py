from uuid import uuid4
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from ..schemas.errors import ErrorResponse

ERRORS = {
    "authentication_required": (401, "请先登录。"),
    "authentication_failed": (401, "密码不正确。"),
    "operation_forbidden": (403, "当前操作不允许。"),
    "csrf_invalid": (403, "请求校验失败。"),
    "resource_not_found": (404, "资源不存在。"),
    "revision_conflict": (409, "结果版本已更新，请重新加载。"),
    "review_no_changes": (409, "当前没有待提交的复核修改。"),
    "draft_restore_blocked": (409, "存在新草稿，请先提交复核或明确放弃，再恢复回收内容。"),
    "case_recycled": (409, "病例已在回收站，请先恢复病例再修改或保存。"),
    "conversation_recycled": (409, "对话已在回收站，请先恢复后再修改。"),
    "conversation_in_progress": (409, "对话正在生成或取消中，结束后才能回收。"),
    "draft_pending": (409, "存在未提交的复核草稿，请先提交，或明确选择保存正式/原始结果并保留草稿。"),
    "lease_conflict": (409, "编辑权限已变更。"),
    "maintenance_conflict": (409, "工作区正在维护。"),
    "task_busy": (409, "已有任务正在执行。"),
    "task_state_conflict": (409, "任务状态已变更，请重新加载。"),
    "history_in_progress": (409, "任务尚未结束，暂不能回收历史。"),
    "history_recycle_conflict": (409, "历史回收状态已变化，请重新核对。"),
    "report_in_progress": (409, "报告尚未结束，请结束后再移入回收站。"),
    "batch_detection_in_progress": (409, "本批检测尚未结束，请等待完成、取消或中断后再导出。"),
    "report_recycle_conflict": (409, "报告回收状态已变化，请重新核对。"),
    "report_state_conflict": (409, "报告尚未生成完成或状态已变更。"),
    "advice_state_conflict": (409, "建议状态已变更，请重新加载。"),
    "advice_version_conflict": (409, "建议与所选结果版本不一致或尚未完成。"),
    "patient_archived": (409, "患者已归档，不能提交新任务。"),
    "idempotency_conflict": (409, "请求标识已用于其他内容。"),
    "client_version_mismatch": (409, "页面版本已过期，请重新加载。"),
    "frontend_unavailable": (503, "前后端构建尚未就绪，当前不能编辑。"),
    "upload_too_large": (413, "上传超过限制。"),
    "validation_error": (422, "请求字段不符合要求。"),
    "rate_limited": (429, "请求过于频繁。"),
    "capability_unavailable": (503, "此功能尚未就绪。"),
    "model_unavailable": (503, "模型当前不可用。"),
    "cuda_unavailable": (503, "主机当前无法使用 CUDA，本次检测未受理。"),
    "internal_error": (500, "服务内部错误。"),
}


class ApiError(Exception):
    def __init__(self, code: str, *, details: dict[str, str | int | bool] | None = None):
        if code not in ERRORS:
            raise ValueError("Unknown API error code")
        self.code = code
        self.details = details or {}
        super().__init__(code)


def error_response(request: Request, code: str, *, details=None) -> JSONResponse:
    status, message = ERRORS[code]
    request_id = getattr(request.state, "request_id", None) or uuid4().hex
    body = ErrorResponse(code=code, message=message, request_id=request_id, details=details or {})
    return JSONResponse(body.model_dump(), status_code=status,
                        headers={"X-Request-ID": request_id})


def register_handlers(app):
    @app.exception_handler(ApiError)
    async def service_error(request, exc):
        return error_response(request, exc.code, details=exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return error_response(request, "validation_error")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        code = {401: "authentication_required", 403: "operation_forbidden",
                404: "resource_not_found", 413: "upload_too_large", 422: "validation_error"}.get(exc.status_code)
        if code:
            return error_response(request, code)
        # Preserve protocol statuses (e.g. 405) without echoing exception details.
        response = error_response(request, "operation_forbidden")
        response.status_code = exc.status_code
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        return error_response(request, "internal_error")
