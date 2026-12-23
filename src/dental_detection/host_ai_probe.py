"""Explicit host-only probe: fixed text, one attempt, no provider output persisted."""
from dataclasses import replace
from time import monotonic

from .ai_client import ai_advice_ready, chat_completion, resolve_api_key

PROBE_MESSAGES = [{"role": "user", "content": "请只回复 OK"}]


def error_code(error):
    source = error.__cause__ or error
    name = type(source).__name__
    status = getattr(source, "status_code", None)
    if name in {"APITimeoutError", "TimeoutException", "ReadTimeout", "ConnectTimeout"}:
        return "ai_timeout"
    if name in {"APIConnectionError", "ConnectError"}:
        return "ai_connection_failed"
    if status in {401, 403} or name in {"AuthenticationError", "PermissionDeniedError"}:
        return "ai_authentication_failed"
    if status == 429 or name == "RateLimitError":
        return "ai_rate_limited"
    if status == 404 or name == "NotFoundError":
        return "ai_endpoint_or_model_missing"
    if status in {400, 422}:
        return "ai_request_rejected"
    return "ai_probe_failed"


def probe(settings_provider, target, revision):
    started = monotonic()
    result = dict(connected=False, target=target, configuration_revision=revision, code="ai_unavailable")
    try:
        if settings_provider is None:
            return result
        settings = replace(settings_provider())
        # Capture environment credentials once, just like business admission.
        settings = replace(settings, key_mode="直接 Key 值", api_key=resolve_api_key(settings), save_api_key=False)
        if not ai_advice_ready(settings):
            return result
        if target == "task":
            settings = replace(settings, model=settings.task_model or settings.model)
        response = chat_completion(settings, [dict(message) for message in PROBE_MESSAGES],
            temperature=0, max_tokens=8, request_retries=0)
        if not isinstance(response, str) or not response.strip():
            result["code"] = "ai_empty_response"
        else:
            result.update(connected=True, code="")
    except Exception as exc:
        # Do not stringify service errors, requests, credentials or response text.
        result["code"] = error_code(exc)
    finally:
        result["elapsed_ms"] = max(0, round((monotonic() - started) * 1000))
    return result
