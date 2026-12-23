"""Host-private AI selection; saved credentials contain current-user DPAPI ciphertext only."""
from dataclasses import replace
from pathlib import Path
import re
from urllib.parse import urlsplit

from .host_control_files import HostControlError, checksum, control_bucket, control_path, publish, read_json, valid_id

AI_FILE = "ai-connection.json"


def connection(value, *, request=False):
    fields = {"enabled", "base_url", "model", "task_model", "credential_source", "key_env"}
    if isinstance(value, dict) and value.get("credential_source") == "protected":
        fields.add("protected_key")
    if not isinstance(value, dict) or set(value) != fields or type(value["enabled"]) is not bool:
        raise HostControlError("Invalid AI connection fields")
    for name, maximum in (("base_url", 2048), ("model", 256), ("task_model", 256), ("key_env", 128)):
        text = value[name]
        if not isinstance(text, str) or len(text) > maximum or text != text.strip() or any(ord(char) < 32 for char in text):
            raise HostControlError("Invalid AI connection text")
    parsed = urlsplit(value["base_url"])
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment or not value["model"]):
        raise HostControlError("AI endpoint requires http(s), without credentials, query or fragment")
    try:
        parsed.port
    except ValueError as exc:
        raise HostControlError("Invalid AI endpoint port") from exc
    sources = {"preserve", "environment", "prompt", "protected"} if request else {"legacy", "environment", "prompt", "protected"}
    if value["credential_source"] not in sources:
        raise HostControlError("Unsupported credential source")
    if value["credential_source"] == "environment":
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", value["key_env"]):
            raise HostControlError("Provide an environment variable name, never its value")
    elif value["key_env"]:
        raise HostControlError("Preserved credentials do not accept a variable name")
    if value["credential_source"] == "protected":
        import base64
        try:
            if not isinstance(value["protected_key"], str) or not 1 <= len(value["protected_key"]) <= 44000:
                raise ValueError()
            base64.b64decode(value["protected_key"], validate=True)
        except ValueError as exc:
            raise HostControlError("Invalid protected AI credential") from exc
    return dict(value)


def configure_command(value):
    if (not isinstance(value, dict) or set(value) != {"action", "expected_revision", "connection"}
            or value["action"] != "ai-configure" or type(value["expected_revision"]) is not int
            or value["expected_revision"] < 0):
        raise HostControlError("AI configuration requires its expected revision")
    connection(value["connection"], request=True)
    return value


class HostAiConnection:
    def __init__(self, origin):
        self.origin = Path(origin).expanduser().resolve()

    def _path(self):
        return control_path(control_bucket(self.origin, create=True), AI_FILE)

    def read(self, owner=None):
        try:
            value = read_json(self._path())
        except FileNotFoundError:
            return None
        fields = {"format", "owner_id", "revision", "connection", "content_sha256", "applied_run_id", "applied_request_id"}
        if (not isinstance(value, dict) or set(value) != fields or type(value["format"]) is not int or value["format"] not in {1, 2}
                or not isinstance(value["owner_id"], str) or not value["owner_id"]
                or owner is not None and value["owner_id"] != owner
                or type(value["revision"]) is not int or value["revision"] < 1
                or not valid_id(value["applied_run_id"]) or not valid_id(value["applied_request_id"])
                or value["content_sha256"] != checksum({key: item for key, item in value.items() if key != "content_sha256"})):
            raise HostControlError("Invalid host AI configuration")
        connection(value["connection"])
        if value["format"] == 1 and value["connection"]["credential_source"] not in {"legacy", "environment"}:
            raise HostControlError("Invalid legacy AI configuration")
        return value

    def status(self):
        value = self.read()
        return dict(revision=value["revision"] if value else 0,
            connection={key: item for key, item in value["connection"].items() if key != "protected_key"} if value else None,
            has_saved_key=bool(value and value["connection"]["credential_source"] == "protected"),
            applied_run_id=value["applied_run_id"] if value else None,
            applied_request_id=value["applied_request_id"] if value else None)

    def configure(self, owner, body, *, run_id, request_id):
        configure_command(body)
        if not owner or not valid_id(run_id) or not valid_id(request_id):
            raise HostControlError("Invalid AI configuration identity")
        previous = self.read(owner)
        if (previous["revision"] if previous else 0) != body["expected_revision"]:
            raise HostControlError("AI configuration revision conflict")
        selected = connection(body["connection"], request=True)
        if selected["credential_source"] == "preserve":
            selected.update({name: previous["connection"][name] if previous else default
                for name, default in (("credential_source", "legacy"), ("key_env", ""))})
            if previous and selected["credential_source"] == "protected":
                selected["protected_key"] = previous["connection"]["protected_key"]
        if selected["credential_source"] == "protected":
            from .host_credentials import unprotect_key
            unprotect_key(selected["protected_key"])
        value = dict(format=2, owner_id=owner, revision=body["expected_revision"] + 1, connection=selected,
            applied_run_id=run_id, applied_request_id=request_id)
        value["content_sha256"] = checksum(value)
        current = self.read(owner)
        if (current["content_sha256"] if current else None) != (previous["content_sha256"] if previous else None):
            raise HostControlError("AI configuration revision conflict")
        publish(self._path(), value, replace=True)
        return dict(revision=value["revision"], credential_source=selected["credential_source"])


def resolve_direct_key(profile, prompt=None):
    if profile is None or not profile["connection"]["enabled"]:
        return ""
    selected = connection(profile["connection"])
    from .host_credentials import unprotect_key, validate_key
    if selected["credential_source"] == "protected":
        return unprotect_key(selected["protected_key"])
    if selected["credential_source"] == "prompt":
        return validate_key(prompt()) if prompt else ""
    return ""


def apply_connection(settings, profile, direct_key=""):
    if profile is None:
        return settings
    selected = connection(profile["connection"])
    fields = {name: selected[name] for name in ("enabled", "base_url", "model", "task_model")}
    if selected["credential_source"] == "environment":
        fields.update(key_mode="环境变量", api_key=selected["key_env"], save_api_key=False)
    elif selected["credential_source"] in {"prompt", "protected"}:
        fields.update(enabled=selected["enabled"] and bool(direct_key), key_mode="直接 Key 值", api_key=direct_key, save_api_key=False)
    return replace(settings, **fields)
