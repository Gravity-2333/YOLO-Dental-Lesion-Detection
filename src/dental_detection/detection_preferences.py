"""Atomic workspace detection/viewing defaults, separate from host secrets."""
import json
import os
from pathlib import Path
import re
import stat

from .config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
from .review_store import ReviewStore, ReviewConflict, ReviewNotFound, canonical, digest, now
from .schemas.settings import ChatPreferences, AdvicePreferences, DetectionPreferences, ViewingPreferences, SettingsDetail, SettingsUpdate
from .upload_store import safe_managed_path

PREFERENCES_KEY = "workspace/detection-preferences.json"
MAX_PREFERENCES_BYTES = 2 * 1024 * 1024


class PreferencesConflict(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def validate_document(connection, payload, *, viewing_defaults=None, advice_defaults=None, chat_defaults=None):
    if not isinstance(payload, dict) or set(payload) != {"format", "owner_id", "state", "state_sha256", "receipts"}:
        raise ValueError("Invalid preferences document")
    if type(payload["format"]) is not int or payload["format"] not in {1, 2, 3, 4, 5}:
        raise ValueError("Unsupported preferences format")
    if not isinstance(payload["owner_id"], str) or not connection.execute(
            "SELECT 1 FROM users WHERE id=? AND role='owner' AND is_active=1", (payload["owner_id"],)).fetchone():
        raise ValueError("Preferences owner not found")
    stored = payload["state"]
    if payload["format"] == 1:
        if not isinstance(stored, dict) or set(stored) != {"revision", "updated_at", "detection"}:
            raise ValueError("Invalid legacy preferences state")
        viewing = ViewingPreferences.model_validate(viewing_defaults or {}).model_copy()
        state = SettingsDetail.model_validate({**stored, "viewing": viewing, "advice": advice_defaults or {}, "chat": chat_defaults or {}})
        original = state.model_dump(mode="json", exclude={"viewing", "advice", "chat"})
    elif payload["format"] == 2:
        if not isinstance(stored, dict) or set(stored) != {"revision", "updated_at", "detection", "viewing"}:
            raise ValueError("Invalid format-2 preferences state")
        state = SettingsDetail.model_validate({**stored, "advice": advice_defaults or {}, "chat": chat_defaults or {}})
        original = state.model_dump(mode="json", exclude={"advice", "chat"})
    elif payload["format"] == 3:
        if not isinstance(stored, dict) or set(stored) != {"revision", "updated_at", "detection", "viewing", "advice"}:
            raise ValueError("Invalid format-3 preferences state")
        state = SettingsDetail.model_validate({**stored, "chat": chat_defaults or {}})
        original = state.model_dump(mode="json", exclude={"chat"})
    else:
        state = SettingsDetail.model_validate(stored)
        original = state.model_dump(mode="json")
    if payload["format"] < 5 and "viewing" in original:
        if "enable_compare" in stored.get("viewing", {}):
            raise ValueError("Comparison field requires format 5")
        original["viewing"].pop("enable_compare", None)
    if payload["format"] == 5:
        if "enable_compare" not in stored.get("viewing", {}):
            raise ValueError("Missing comparison preference")
        if not state.viewing.enable_compare and len(state.detection.model_ids) > 1:
            raise ValueError("Invalid single-model preferences")
    if digest(original) != payload["state_sha256"]:
        raise ValueError("Preferences state digest mismatch")
    if (state.revision == 0) != (state.updated_at is None):
        raise ValueError("Preferences revision timestamp mismatch")
    receipts = payload["receipts"]
    if not isinstance(receipts, dict):
        raise ValueError("Invalid preferences receipts")
    for key, receipt in receipts.items():
        fields = {"request_sha256", "detection_sha256", "revision"} if payload["format"] == 1 else {
            "request_sha256", "preferences_sha256", "revision", "scope"}
        content_field = "detection_sha256" if payload["format"] == 1 else "preferences_sha256"
        if (not re.fullmatch(r"[0-9a-f]{64}", key) or not isinstance(receipt, dict)
                or set(receipt) != fields
                or any(not isinstance(receipt[field], str) or not re.fullmatch(r"[0-9a-f]{64}", receipt[field])
                       for field in ("request_sha256", content_field))
                or type(receipt["revision"]) is not int or not 0 <= receipt["revision"] <= state.revision):
            raise ValueError("Invalid preferences receipt")
        scopes = {"detection", "all"} if payload["format"] == 2 else {"detection", "detection_viewing", "all"}
        if payload["format"] >= 4:
            scopes.add("detection_viewing_advice")
        if payload["format"] == 5:
            scopes.add("without_compare")
        if payload["format"] != 1 and receipt["scope"] not in scopes:
            raise ValueError("Invalid preferences receipt scope")
    return state


class DetectionPreferencesStore:
    def __init__(self, root, *, registry=None, default_name=None, viewing_defaults=None, advice_defaults=None, chat_defaults=None):
        self.root = Path(root).resolve()
        self.reviews = ReviewStore(root)
        self.registry = MODEL_REGISTRY if registry is None else registry
        self.default_name = DEFAULT_MODEL_NAME if default_name is None else default_name
        self.viewing_defaults = ViewingPreferences.model_validate(viewing_defaults or {})
        self.advice_defaults = advice_defaults
        self.chat_defaults = chat_defaults

    def _advice_defaults(self):
        defaults = self.advice_defaults() if callable(self.advice_defaults) else self.advice_defaults
        return AdvicePreferences.model_validate(defaults or {})

    def _chat_defaults(self):
        defaults = self.chat_defaults() if callable(self.chat_defaults) else self.chat_defaults
        return ChatPreferences.model_validate(defaults or {})

    def _load(self, connection, owner):
        if not connection.execute("SELECT 1 FROM users WHERE id=? AND role='owner' AND is_active=1", (owner,)).fetchone():
            raise ReviewNotFound("Preferences owner not found")
        path = safe_managed_path(self.root, PREFERENCES_KEY)
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            configured = self.registry.get(self.default_name)
            if configured is None:
                raise ReviewConflict("Configured default model missing")
            state = SettingsDetail(revision=0, detection=DetectionPreferences(model_ids=[configured["model_id"]]),
                viewing=self.viewing_defaults.model_copy(), advice=self._advice_defaults(), chat=self._chat_defaults())
            return state, {}
        with os.fdopen(descriptor, "rb") as stream:
            info, current = os.fstat(stream.fileno()), path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_ino != current.st_ino
                    or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or info.st_size > MAX_PREFERENCES_BYTES):
                raise ValueError("Invalid preferences file")
            content = stream.read(MAX_PREFERENCES_BYTES + 1)
        if len(content) > MAX_PREFERENCES_BYTES:
            raise ValueError("Preferences file too large")
        payload = json.loads(content)
        state = validate_document(connection, payload, viewing_defaults=self.viewing_defaults,
            advice_defaults=self._advice_defaults() if isinstance(payload, dict) and payload.get("format") in {1, 2} else None,
            chat_defaults=self._chat_defaults() if isinstance(payload, dict) and payload.get("format") in {1, 2, 3} else None)
        if payload["owner_id"] != owner:
            raise ReviewNotFound("Preferences owner mismatch")
        receipts = payload["receipts"]
        if payload["format"] == 1:
            receipts = {key: dict(request_sha256=value["request_sha256"], preferences_sha256=value["detection_sha256"],
                revision=value["revision"], scope="detection") for key, value in receipts.items()}
        elif payload["format"] == 2:
            receipts = {key: {**value, "scope": "detection_viewing" if value["scope"] == "all" else value["scope"]}
                for key, value in receipts.items()}
        elif payload["format"] == 3:
            receipts = {key: {**value, "scope": "detection_viewing_advice" if value["scope"] == "all" else value["scope"]}
                for key, value in receipts.items()}
        elif payload["format"] == 4:
            receipts = {key: {**value, "scope": "without_compare" if value["scope"] == "all" else value["scope"]}
                for key, value in receipts.items()}
        return state, receipts

    def read(self, owner):
        with self.reviews.connection() as connection:
            return self._load(connection, owner)[0]

    def update(self, owner, session, request, key):
        """The HTTP adapter holds the edit lease fence throughout this call."""
        request = SettingsUpdate.model_validate(request.model_dump(mode="json") if isinstance(request, SettingsUpdate) else request)
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        command = request.model_dump(mode="json")
        receipt_key = digest(dict(owner=owner, session=session, action="detection_preferences", key=key))
        with self.reviews.connection(True) as connection:
            state, receipts = self._load(connection, owner)
            previous = receipts.get(receipt_key)
            if previous is not None:
                # A legacy detection-only receipt cannot authorize a new write
                # that also contains viewing fields. Preserve it, never replay it.
                if previous["scope"] != "all" or previous["request_sha256"] != digest(command):
                    raise PreferencesConflict("idempotency_conflict")
                if previous["preferences_sha256"] != preferences_digest(state):
                    raise PreferencesConflict("revision_conflict")
                return state
            if state.revision != request.expected_revision:
                raise PreferencesConflict("revision_conflict")
            known = {value["model_id"] for value in self.registry.values()}
            # Keep a previously saved missing model visible, without allowing
            # a new arbitrary model ID or silently substituting another one.
            if any(model not in known and model not in state.detection.model_ids for model in request.detection.model_ids):
                raise PreferencesConflict("model_unavailable")
            changed = request.detection != state.detection or request.viewing != state.viewing or request.advice != state.advice or request.chat != state.chat
            updated = SettingsDetail(revision=state.revision + int(changed),
                updated_at=now() if changed else state.updated_at, detection=request.detection, viewing=request.viewing,
                advice=request.advice, chat=request.chat)
            receipts[receipt_key] = dict(request_sha256=digest(command),
                preferences_sha256=preferences_digest(updated), revision=updated.revision, scope="all")
            value = updated.model_dump(mode="json")
            payload = dict(format=5, owner_id=owner, state=value, state_sha256=digest(value), receipts=receipts)
            validate_document(connection, payload)
            content = canonical(payload).encode("utf-8")
            if len(content) > MAX_PREFERENCES_BYTES:
                raise ValueError("Preferences receipt limit exceeded")
            path = safe_managed_path(self.root, PREFERENCES_KEY)
            pending = safe_managed_path(self.root, PREFERENCES_KEY + ".tmp")
            # A previous interrupted publication is never treated as committed.
            pending.unlink(missing_ok=True)
            try:
                with pending.open("xb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                pending.replace(path)
            finally:
                pending.unlink(missing_ok=True)
            return updated


def preferences_digest(value):
    return digest(dict(detection=value.detection.model_dump(mode="json"), viewing=value.viewing.model_dump(mode="json"),
        advice=value.advice.model_dump(mode="json"), chat=value.chat.model_dump(mode="json")))
