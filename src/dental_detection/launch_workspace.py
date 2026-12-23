"""Private, atomic workspace selection anchored to the original launch argument."""
from pathlib import Path
import re

from .host_control_files import HostControlError, checksum, control_bucket, control_path, publish, read_json, valid_id
from .workspace_preferences import validated_preferences

SELECTION = "active-workspace.json"
MAX_SELECTION_BYTES = 8 * 1024 * 1024


class LaunchWorkspace:
    def __init__(self, origin):
        self.origin = Path(origin).expanduser().resolve()

    def read(self, *, create_control=True):
        bucket = control_bucket(self.origin, create=create_control, allow_missing=not create_control)
        if bucket is None:
            return None
        path = control_path(bucket, SELECTION)
        try:
            value = read_json(path, max_bytes=MAX_SELECTION_BYTES)
        except FileNotFoundError:
            return None
        required = {"format", "origin", "active", "previous", "owner_id", "revision", "preferences", "restore_id", "archive_sha256", "content_sha256"}
        if (not isinstance(value, dict) or set(value) != required or type(value["format"]) is not int or value["format"] != 1
                or type(value["revision"]) is not int or value["revision"] < 1 or not valid_id(value["restore_id"])
                or not isinstance(value["owner_id"], str) or not value["owner_id"]
                or not isinstance(value["archive_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", value["archive_sha256"])):
            raise HostControlError("Invalid launch workspace selection")
        for field in ("origin", "active", "previous"):
            if not isinstance(value[field], str) or not Path(value[field]).is_absolute():
                raise HostControlError("Invalid launch workspace path")
        if Path(value["origin"]).resolve() != self.origin:
            raise HostControlError("Launch workspace identity mismatch")
        if value["content_sha256"] != checksum({key: item for key, item in value.items() if key != "content_sha256"}):
            raise HostControlError("Launch selection digest mismatch")
        validated_preferences(value["preferences"])
        return value

    def selected(self):
        value = self.read()
        return Path(value["active"]).resolve() if value else self.origin

    def activate(self, current, target, owner, preferences, restore_id, archive_sha256):
        existing = self.read()
        if ((Path(existing["active"]).resolve() if existing else self.origin) != Path(current).resolve()
                or existing is not None and existing["owner_id"] != owner):
            raise HostControlError("Launch selection changed during restore")
        if not valid_id(restore_id) or not re.fullmatch(r"[0-9a-f]{64}", archive_sha256):
            raise HostControlError("Invalid restore selection identity")
        value = dict(format=1, origin=str(self.origin), active=str(Path(target).resolve()),
            previous=str(Path(current).resolve()), owner_id=owner, revision=existing["revision"] + 1 if existing else 1,
            preferences=validated_preferences(preferences), restore_id=restore_id, archive_sha256=archive_sha256)
        value["content_sha256"] = checksum(value)
        publish(control_path(control_bucket(self.origin), SELECTION), value, replace=True, max_bytes=MAX_SELECTION_BYTES)
        return value
