"""Host password configuration, excluded from workspace backup data directories."""
from dataclasses import asdict
from importlib.metadata import version
import json
import os
import secrets
from pathlib import Path

from argon2 import PasswordHasher, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type
from pydantic import TypeAdapter
from .schemas.common import ResourceId


class PasswordConfigurationError(ValueError):
    pass


def default_password_path():
    return Path.home() / "YOLO-Dental-Lesion-Detection" / "security" / "password.json"


class PasswordStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_password_path()
        self.hasher = PasswordHasher()

    def _new_record(self, owner_id, password):
        owner_id = TypeAdapter(ResourceId).validate_python(owner_id)
        if not isinstance(password, str) or len(password) < 12:
            raise ValueError("Password must contain at least 12 characters")
        encoded = self.hasher.hash(password)
        parameters = asdict(extract_parameters(encoded))
        parameters["type"] = parameters["type"].name
        return dict(format_version=1, owner_id=owner_id, password_hash=encoded,
                    library="argon2-cffi", library_version=version("argon2-cffi"), parameters=parameters)

    def initialize(self, owner_id, password):
        record = self._new_record(owner_id, password)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            self.path.unlink(missing_ok=True)
            raise

    def change(self, current_password, new_password):
        """Host maintenance only; caller must hold the running service's security guard."""
        old = self._record()
        try:
            self.hasher.verify(old["password_hash"], current_password)
        except VerifyMismatchError as exc:
            raise PermissionError("Current password rejected") from exc
        except (VerificationError, InvalidHashError) as exc:
            raise PasswordConfigurationError("Password verification unavailable") from exc
        replacement = self._new_record(old["owner_id"], new_password)
        pending = self.path.with_name(f".{self.path.name}.{secrets.token_hex(16)}.pending")
        descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        published = False
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(replacement, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            if self._record() != old:
                raise PasswordConfigurationError("Password configuration changed during maintenance")
            os.replace(pending, self.path)
            published = True
        finally:
            if not published:
                pending.unlink(missing_ok=True)

    def _record(self):
        try:
            if self.path.is_symlink() or self.path.stat().st_size > 16384:
                raise PasswordConfigurationError("Invalid password configuration")
            record = json.loads(self.path.read_text(encoding="utf-8"))
            if record.get("format_version") != 1 or record.get("library") != "argon2-cffi":
                raise PasswordConfigurationError("Unsupported password configuration")
            TypeAdapter(ResourceId).validate_python(record["owner_id"])
            if extract_parameters(record["password_hash"]).type is not Type.ID:
                raise PasswordConfigurationError("Argon2id password configuration required")
            return record
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise PasswordConfigurationError("Password configuration unavailable") from exc

    @property
    def owner_id(self):
        return self._record()["owner_id"]

    def verify(self, password):
        return self.authenticate(password) is not None

    def authenticate(self, password):
        record = self._record()
        try:
            self.hasher.verify(record["password_hash"], password)
            return record["owner_id"]
        except VerifyMismatchError:
            return None
        except (VerificationError, InvalidHashError) as exc:
            raise PasswordConfigurationError("Password verification unavailable") from exc
