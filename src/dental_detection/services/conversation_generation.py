"""One-file atomic message admission, generation receipts and terminal publication."""
from copy import deepcopy

from ..review_store import digest, now, ReviewConflict, ReviewNotFound
from ..workspace_maintenance import persistence_guard
from ..schemas.conversations import ConversationRewrite, MessageMetadata
from .conversation_history import rewrite_messages
from .chat_contract import ACTIVE_CHAT, ChatSend, chat_busy, public_generation
from .versioned_conversations import ConversationConflict, validate_context_reference
from .conversation_lifecycle import require_active


class ConversationGeneration:
    def __init__(self, conversations, owner):
        self.conversations, self.owner = conversations, owner

    def _all(self):
        folder = self.conversations._path("0" * 64).parent
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            if len(path.stem) == 64:
                yield self.conversations._read(self.owner, path.stem)

    @staticmethod
    def _receipt(payload, identity):
        return dict(conversation_id=payload["conversation_id"], revision=payload["revision"],
            generation=public_generation(payload["generations"][identity]))

    def submit(self, owner, session, conversation, request, key, *, capture=None):
        request = ChatSend.model_validate(request.model_dump() if isinstance(request, ChatSend) else request)
        return self._submit(owner, session, conversation, request, key, action="send", capture=capture)

    def rewrite(self, owner, session, conversation, request, key, *, capture=None):
        request = ConversationRewrite.model_validate(
            request.model_dump() if isinstance(request, ConversationRewrite) else request)
        return self._submit(owner, session, conversation, request, key, action="rewrite", capture=capture)

    def _submit(self, owner, session, conversation, request, key, *, action, capture):
        if owner != self.owner:
            raise ReviewNotFound("Conversation owner not found")
        if (action == "send" and not request.message.strip()) or not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid chat request")
        identity = digest(dict(owner=owner, session=session, conversation=conversation, action=action, key=key))
        request_hash = digest(request.model_dump(mode="json"))
        with persistence_guard(write=True), self.conversations.reviews.connection() as connection:
            payload = self.conversations._read(owner, conversation)
            require_active(payload)
            records = payload.setdefault("generations", {})
            if identity in records:
                if records[identity]["request_sha256"] != request_hash:
                    raise ConversationConflict("idempotency_conflict")
                return self._receipt(payload, identity), False, None
            if request.expected_revision != payload["revision"]:
                raise ConversationConflict("revision_conflict")
            if chat_busy(payload):
                raise ConversationConflict("task_busy")
            validate_context_reference(connection, payload)
            if action == "rewrite":
                rewrite_messages(payload, request)
            elif request.retry_generation_id is not None:
                old = records.get(request.retry_generation_id)
                if (not old or payload.get("latest_generation_id") != request.retry_generation_id
                        or old["status"] not in {"failed", "cancelled", "interrupted"}
                        or old["message_index"] != len(payload["messages"]) - 1
                        or payload["messages"][-1]["content"] != request.message):
                    raise ConversationConflict("revision_conflict")
            else:
                payload["messages"].append(dict(role="user", content=request.message))
            stamp = now()
            payload.update(revision=payload["revision"] + 1, updated_at=stamp,
                messages_sha256=digest(payload["messages"]), latest_generation_id=identity)
            records[identity] = dict(generation_id=identity, request_sha256=request_hash, status="queued",
                message_index=len(payload["messages"]) - 1, accepted_revision=payload["revision"],
                messages_sha256=payload["messages_sha256"], context_sha256=payload["context_sha256"],
                created_at=stamp, updated_at=stamp, error_code="")
            configuration = capture() if capture else None
            self.conversations._publish(conversation, payload)
            return self._receipt(payload, identity), True, configuration

    def claim(self):
        with persistence_guard(write=True):
            for payload in self._all():
                for job in payload.get("generations", {}).values():
                    if job["status"] == "queued":
                        job.update(status="running", updated_at=now())
                        self.conversations._publish(payload["conversation_id"], payload)
                        return dict(id=job["generation_id"], conversation_id=payload["conversation_id"])
        return None

    def snapshot(self, execution):
        with persistence_guard(), self.conversations.reviews.connection() as connection:
            payload = self.conversations._read(self.owner, execution["conversation_id"])
            job = payload.get("generations", {}).get(execution["id"])
            if not job or job["status"] not in {"running", "cancelling"}:
                raise ReviewConflict("Chat generation is no longer active")
            context = validate_context_reference(connection, payload)
            return dict(context=deepcopy(context), messages=deepcopy(payload["messages"]),
                cancelled=job["status"] == "cancelling",
                is_cancelled=lambda: self.is_cancelled(execution),
                automatic_title=payload.get("title_source", "automatic" if payload["title"] == "新对话" else "manual") == "automatic")

    def is_cancelled(self, execution):
        with persistence_guard():
            payload = self.conversations._read(self.owner, execution["conversation_id"])
            job = payload.get("generations", {}).get(execution["id"])
            return not job or job["status"] != "running"

    def finish(self, execution, result):
        with persistence_guard(write=True), self.conversations.reviews.connection() as connection:
            payload = self.conversations._read(self.owner, execution["conversation_id"])
            job = payload.get("generations", {}).get(execution["id"])
            if not job or job["status"] not in {"running", "cancelling"}:
                return
            validate_context_reference(connection, payload)
            stamp = now()
            if job["status"] == "cancelling":
                status, error = "cancelled", ""
            elif result.get("error_code"):
                status, error = "failed", result["error_code"]
            else:
                text = result.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 20000:
                    raise ValueError("Invalid generated chat response")
                message = dict(role="assistant", content=text)
                if result.get("metadata"):
                    message["metadata"] = MessageMetadata.model_validate(result["metadata"]).model_dump(mode="json", exclude_none=True)
                payload["messages"].append(message)
                if result.get("title"):
                    title = result["title"]
                    if not isinstance(title, str) or not title.strip() or len(title) > 80:
                        raise ValueError("Invalid automatic title")
                    payload.update(title=title, title_source="automatic")
                status, error = "succeeded", ""
            job.update(status=status, error_code=error, updated_at=stamp)
            payload.update(revision=payload["revision"] + 1, updated_at=stamp, messages_sha256=digest(payload["messages"]))
            self.conversations._publish(payload["conversation_id"], payload)

    def fail(self, execution):
        self.finish(execution, dict(error_code="ai_failed"))

    def cancel(self, owner, conversation, identity):
        with persistence_guard(write=True):
            if owner != self.owner:
                raise ReviewNotFound("Conversation not found")
            payload = self.conversations._read(owner, conversation)
            job = payload.get("generations", {}).get(identity)
            if job is None:
                raise ReviewNotFound("Chat generation not found")
            if job["status"] in {"queued", "running"}:
                stamp = now()
                queued = job["status"] == "queued"
                job.update(status="cancelled" if queued else "cancelling", updated_at=stamp)
                if queued:
                    payload.update(revision=payload["revision"] + 1, updated_at=stamp)
                self.conversations._publish(conversation, payload)
            return self._receipt(payload, identity)

    def recover_interrupted(self):
        """A new service never automatically resends an external AI request."""
        with persistence_guard(write=True):
            for payload in self._all():
                jobs = [job for job in payload.get("generations", {}).values() if job["status"] in ACTIVE_CHAT]
                if not jobs:
                    continue
                stamp = now()
                for job in jobs:
                    job.update(status="interrupted", error_code="generation_interrupted", updated_at=stamp)
                payload.update(revision=payload["revision"] + 1, updated_at=stamp)
                self.conversations._publish(payload["conversation_id"], payload)
