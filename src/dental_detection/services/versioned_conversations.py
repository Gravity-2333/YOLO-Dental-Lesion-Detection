"""Version-bound JSON conversations; existing legacy files stay untouched."""
import os
from pathlib import Path
import re
from uuid import uuid4
from pydantic import TypeAdapter

from ..conversation_store import (MAX_CONVERSATION_FILE_BYTES, _normalize_messages,
                                  _normalize_title, _read_conversation_payload)
from ..review_store import ReviewStore, ReviewNotFound, ReviewConflict, canonical, digest, now
from ..schemas.common import Page
from ..schemas.conversations import ConversationCreate, ConversationDetail, ConversationSummary, ConversationMessage, ConversationRename
from ..schemas.reports import ReportTarget
from ..upload_store import safe_managed_path
from ..workspace_maintenance import persistence_guard
from .result_versions import ResultVersions
from .chat_contract import validate_generations, chat_busy, public_generation
from ..schemas.conversations import ConversationOrigin, ConversationHistorySummary
from .conversation_lifecycle import lifecycle, public_lifecycle, require_active


class ConversationConflict(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def validate_payload(payload):
    """Pure validation also used by backup, without rewriting conversation files."""
    if not isinstance(payload, dict) or payload.get("format_version") != 2:
        raise ValueError("Invalid versioned conversation format")
    context = payload.get("result_context")
    if not isinstance(context, dict) or digest(context) != payload.get("context_sha256"):
        raise ValueError("Conversation context digest mismatch")
    if payload.get("owner_id") != context.get("owner_id") or payload.get("patient_id") != context.get("patient_id"):
        raise ValueError("Conversation context owner mismatch")
    if not re.fullmatch(r"[a-f0-9]{64}", str(payload.get("conversation_id", ""))):
        raise ValueError("Invalid conversation identity")
    messages = [ConversationMessage.model_validate(value).model_dump(mode="json", exclude_none=True)
                for value in payload.get("messages", [])]
    if digest(messages) != payload.get("messages_sha256"):
        raise ValueError("Conversation messages digest mismatch")
    if type(payload.get("revision")) is not int:
        raise ValueError("Invalid conversation revision")
    if payload.get("title_source", "automatic") not in {"automatic", "manual"}:
        raise ValueError("Invalid title source")
    validate_generations(payload)
    if lifecycle(payload)["state"] == "trashed" and chat_busy(payload):
        raise ValueError("Recycled conversation cannot have an active generation")
    if payload.get("branch_origin") is not None:
        ConversationOrigin.model_validate(payload["branch_origin"])
    receipts = payload.get("rename_receipts", {})
    if not isinstance(receipts, dict):
        raise ValueError("Invalid conversation receipts")
    for identity, receipt in receipts.items():
        if (not re.fullmatch(r"[a-f0-9]{64}", str(identity)) or not isinstance(receipt, dict)
                or not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get("request_sha256", "")))
                or not isinstance(receipt.get("title"), str) or not 1 <= len(receipt["title"]) <= 80
                or type(receipt.get("revision")) is not int
                or not 0 <= receipt["revision"] <= payload["revision"]):
            raise ValueError("Invalid conversation rename receipt")
    ConversationDetail(conversation_id=payload["conversation_id"], patient_id=payload["patient_id"],
        task_id=context["task_id"], image_id=context["image_id"], model_id=context["model_id"],
        target=context["target"], raw_version=context["raw_version"], title=payload["title"], revision=payload["revision"],
        advice_id=context.get("advice", {}).get("advice_id"), stale=False, created_at=payload["created_at"],
        updated_at=payload["updated_at"], messages=messages)
    return context


def validate_context_reference(connection, payload):
    context = validate_payload(payload)
    try:
        bound = ResultVersions.bind(connection, payload["owner_id"], task_id=context["task_id"], image_id=context["image_id"],
            model_id=context["model_id"], target=TypeAdapter(ReportTarget).validate_python(context["target"])).payload
        if any(context[key] != bound[key] for key in ("raw", "boxes", "detections", "review_status", "all_confirmed", "raw_version", "patient_id")):
            raise ValueError("Stored conversation result projection mismatch")
        if context.get("advice") is not None:
            from ..advice_store import AdviceStore
            advice = AdviceStore.report_payload(connection, payload["owner_id"], context["advice"]["advice_id"], bound)
            if advice != context["advice"]:
                raise ValueError("Stored conversation advice mismatch")
    except (ValueError, KeyError, TypeError) as exc:
        raise ReviewConflict("Conversation source context unavailable") from exc
    return context


class VersionedConversations:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.reviews = ReviewStore(root)

    def _path(self, conversation):
        if not re.fullmatch(r"[a-f0-9]{64}", str(conversation)):
            raise ReviewNotFound("Conversation not found")
        try:
            return safe_managed_path(self.root, f"conversations/versioned/{conversation}.json")
        except ValueError as exc:
            raise ReviewConflict("Conversation path unavailable") from exc

    def _read(self, owner, conversation):
        path = self._path(conversation)
        if not path.is_file():
            raise ReviewNotFound("Conversation not found")
        try:
            payload = _read_conversation_payload(path)
        except (ValueError, OSError) as exc:
            raise ReviewConflict("Conversation file unavailable") from exc
        if payload.get("owner_id") != owner:
            raise ReviewNotFound("Conversation not found")
        try:
            validate_payload(payload)
        except (ValueError, KeyError, TypeError) as exc:
            raise ReviewConflict("Conversation file content invalid") from exc
        if payload["conversation_id"] != conversation:
            raise ReviewConflict("Conversation identity mismatch")
        return payload

    @staticmethod
    def _response(connection, owner, payload):
        context = validate_context_reference(connection, payload)
        return ConversationDetail(conversation_id=payload["conversation_id"], patient_id=payload["patient_id"],
            task_id=context["task_id"], image_id=context["image_id"], model_id=context["model_id"],
            target=context["target"], raw_version=context["raw_version"], title=payload["title"], revision=payload["revision"],
            advice_id=context.get("advice", {}).get("advice_id"),
            stale=ResultVersions.stale(connection, owner, context["raw_version"], context["target"]),
            created_at=payload["created_at"], updated_at=payload["updated_at"], messages=payload["messages"],
            **public_lifecycle(payload),
            generation=public_generation(payload["generations"][payload["latest_generation_id"]]) if payload.get("generations") else None,
            branch_origin=payload.get("branch_origin"),
            message_history=[{name: record[name] for name in ConversationHistorySummary.model_fields}
                for _, record in sorted(payload.get("message_history", {}).items(), key=lambda item: int(item[0]), reverse=True)])

    def _publish(self, conversation, payload):
        validate_payload(payload)
        data = canonical(payload).encode("utf-8")
        if len(data) > MAX_CONVERSATION_FILE_BYTES:
            raise ValueError("Conversation exceeds storage limit")
        path = self._path(conversation)
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = safe_managed_path(self.root, f"conversations/versioned/.{conversation}.{uuid4().hex}.pending")
        try:
            with pending.open("xb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)

    def create(self, owner, session, request, key):
        """Caller holds a lease fence; deterministic identity deduplicates creates."""
        request = ConversationCreate.model_validate(request.model_dump(mode="json") if isinstance(request, ConversationCreate) else request)
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        identity = digest(dict(owner=owner, session=session, action="conversation", key=key))
        request_hash = digest(request.model_dump(mode="json", exclude_none=True))
        with persistence_guard(write=True), self.reviews.connection() as connection:
            if self._path(identity).exists():
                previous = self._read(owner, identity)
                if previous["request_sha256"] != request_hash:
                    raise ConversationConflict("idempotency_conflict")
                return self._response(connection, owner, previous)
            context = ResultVersions.bind(connection, owner, task_id=request.task_id, image_id=request.image_id,
                                          model_id=request.model_id, target=request.target).payload
            if request.advice_id is not None:
                from ..advice_store import AdviceStore
                context["advice"] = AdviceStore.report_payload(connection, owner, request.advice_id, context)
            stamp = now()
            payload = dict(format_version=2, conversation_id=identity, owner_id=owner, patient_id=context["patient_id"],
                           result_context=context, context_sha256=digest(context), request_sha256=request_hash,
                           title=_normalize_title(request.title, []), title_source="manual" if request.title.strip() else "automatic", revision=0, messages=[], messages_sha256=digest([]),
                           created_at=stamp, updated_at=stamp)
            result = self._response(connection, owner, payload)
            self._publish(identity, payload)
            return result

    def detail(self, owner, conversation):
        with persistence_guard(), self.reviews.connection() as connection:
            return self._response(connection, owner, self._read(owner, conversation))

    def rename(self, owner, session, conversation, request, key):
        """Caller holds the lease fence; title and receipt publish in one atomic file replacement."""
        request = ConversationRename.model_validate(request.model_dump() if isinstance(request, ConversationRename) else request)
        if not request.title.strip() or not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid conversation rename")
        identity = digest(dict(owner=owner, session=session, action="rename", key=key))
        request_hash = digest(request.model_dump(mode="json"))
        with persistence_guard(write=True), self.reviews.connection() as connection:
            payload = self._read(owner, conversation)
            require_active(payload)
            receipts = payload.get("rename_receipts", {})
            if not isinstance(receipts, dict):
                raise ReviewConflict("Invalid conversation receipts")
            previous = receipts.get(identity)
            if previous is not None:
                if previous["request_sha256"] != request_hash:
                    raise ConversationConflict("idempotency_conflict")
                # A newer rename must never be silently rolled back by an old retry.
                if payload["title"] != previous["title"]:
                    raise ConversationConflict("revision_conflict")
                return self._response(connection, owner, payload)
            if request.expected_revision != payload["revision"]:
                raise ConversationConflict("revision_conflict")
            if chat_busy(payload):
                raise ConversationConflict("task_busy")
            title = _normalize_title(request.title)
            if title != payload["title"] or payload.get("title_source") != "manual":
                payload.update(title=title, title_source="manual", revision=payload["revision"] + 1, updated_at=now())
            receipts[identity] = dict(request_sha256=request_hash, title=title, revision=payload["revision"])
            payload["rename_receipts"] = receipts
            result = self._response(connection, owner, payload)
            self._publish(conversation, payload)
            return result

    def list(self, owner, query, patient_id=None, keyword="", trashed=False):
        if not isinstance(keyword, str) or len(keyword) > 200:
            raise ValueError("Invalid conversation search")
        needle = keyword.strip().casefold()
        with persistence_guard(), self.reviews.connection() as connection:
            folder = self._path("0" * 64).parent
            records = []
            for path in folder.glob("*.json") if folder.is_dir() else ():
                if not re.fullmatch(r"[a-f0-9]{64}", path.stem):
                    continue
                try:
                    payload = self._read(owner, path.stem)
                except ReviewNotFound:
                    continue
                if ((patient_id is None or payload["patient_id"] == patient_id)
                        and (lifecycle(payload)["state"] == "trashed") == trashed
                        and (not needle or needle in payload["title"].casefold())):
                    detail = self._response(connection, owner, payload)
                    records.append(ConversationSummary.model_validate(detail.model_dump(exclude={"messages", "generation", "branch_origin", "message_history"})))
            records.sort(key=lambda value: (value.updated_at, value.conversation_id), reverse=True)
            start = (query.page - 1) * query.page_size
            return Page[ConversationSummary](items=records[start:start + query.page_size], total=len(records), page=query.page, page_size=query.page_size)

    def save_messages(self, owner, conversation, *, expected_revision, messages):
        """Internal server API for future chat orchestration, not a client role writer."""
        if not isinstance(messages, list):
            raise ValueError("Messages must be a list")
        normalized = [ConversationMessage.model_validate(value).model_dump(mode="json", exclude_none=True)
                      for value in _normalize_messages(messages)]
        with persistence_guard(write=True), self.reviews.connection() as connection:
            payload = self._read(owner, conversation)
            require_active(payload)
            if type(expected_revision) is not int or expected_revision != payload["revision"]:
                raise ConversationConflict("revision_conflict")
            if payload.get("generations"):
                raise ConversationConflict("revision_conflict")
            if normalized == payload["messages"]:
                return self._response(connection, owner, payload)
            payload.update(messages=normalized, messages_sha256=digest(normalized), revision=payload["revision"] + 1, updated_at=now())
            result = self._response(connection, owner, payload)
            self._publish(conversation, payload)
            return result
