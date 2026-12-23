"""Serial owner-only mailbox adapter for maintenance on a live service."""
import logging
import sqlite3
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

from .api.workspace_validation import WorkspaceUpgradeRequired
from .host_control_files import MARKER, HostControlError, checksum, command, control_folder, control_path, private_directory, publish, read_json, valid_id
from .workspace_maintenance import host_maintenance, mark_restart_required, MaintenanceError, background_operation
from .workspace_backup import BackupError, create_workspace_backup, inspect_workspace_backup, file_digest
from .model_probe import ModelCheckError
from .host_models import HostModels, ModelConfigurationError

logger = logging.getLogger(__name__)


class HostControlService:
    def __init__(self, root, *, owner_id, launch_root=None, settings_provider=None, ai_revision=0,
                 shutdown_callback=None, login_service=None, require_current_workspace=False):
        self.root = Path(root).resolve()
        self.owner_id = owner_id
        self.launch_root = Path(launch_root).resolve() if launch_root is not None else self.root
        self.settings_provider = settings_provider
        self.ai_revision = ai_revision
        self.shutdown_callback = shutdown_callback
        self.login_service = login_service
        self.require_current_workspace = require_current_workspace
        self.run_id = uuid4().hex
        self.folder = None
        self._stop = Event()
        self._thread = None
        self._seen = set()

    def start(self):
        if self._thread is not None:
            raise RuntimeError("Host control already started")
        self.folder = control_folder(self.root, self.run_id, create=True)
        self._thread = Thread(target=self._run, name="dental-host-control", daemon=False)
        try:
            publish(control_path(self.root, MARKER), dict(format=1, run_id=self.run_id), replace=True)
            self._thread.start()
        except BaseException:
            self.close()
            raise

    def close(self):
        self._stop.set()
        if self._thread is not None and self._thread.ident is not None:
            self._thread.join()
        self._retire_marker()
        # Retain private request/result receipts for an interrupted CLI. Do not
        # recursively remove directories or another service run's files.

    def _retire_marker(self):
        try:
            marker = control_path(self.root, MARKER)
            if read_json(marker) == dict(format=1, run_id=self.run_id):
                marker.unlink()
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            logger.warning("Could not retire host-control marker")

    def _execute(self, value, request_id):
        selected = command(value)
        if selected['action'] == 'password-change':
            from .host_password import apply_change
            if self.login_service is None:
                raise HostControlError('Password maintenance unavailable')
            # Match business writes: session/lease lock before persistence barrier.
            with self.login_service.sessions.security_guard(), host_maintenance():
                return apply_change(self.login_service, selected, self.run_id, request_id)
        if selected['action'] == 'shutdown':
            if self.shutdown_callback is None:
                raise HostControlError('This launcher does not support graceful shutdown')
            self.shutdown_callback()
            self._stop.set()
            return dict(shutdown_requested=True, process_exited=False,
                message='已请求正常停止；服务将结束连接并等待已受理后台工作完成，当前回执不代表进程已退出。')
        if selected['action'] == 'asset-audit':
            from .asset_audit import audit_assets
            return audit_assets(self.root, self.owner_id)
        if selected["action"] == "ai-test":
            from .host_ai_probe import probe
            if self.ai_revision is None or selected["expected_revision"] != self.ai_revision:
                return dict(connected=False, target=selected["target"], configuration_revision=self.ai_revision,
                    code="ai_configuration_conflict", elapsed_ms=0)
            # Reserve against maintenance without holding the persistence lock
            # during network I/O. The serialized mailbox prevents duplicate probes.
            with background_operation():
                return probe(self.settings_provider, selected["target"], self.ai_revision)
        with host_maintenance():
            if selected["action"] == "ai-configure":
                from .host_ai import HostAiConnection
                configured = HostAiConnection(self.launch_root).configure(self.owner_id, selected,
                    run_id=self.run_id, request_id=request_id)
                mark_restart_required(str(self.root))
                return dict(configured, restart_required=True)
            if selected["action"] == "model-check":
                from .host_model_check import check_host_model
                return dict(check_host_model(self.folder, request_id, selected), owner_id=self.owner_id)
            if selected["action"] == "model-register":
                from .host_control_client import result
                from .model_runtime import runtime_identity
                checked_folder = control_folder(self.root, selected["check_run_id"])
                checked_request = read_json(control_path(checked_folder, selected["check_request_id"] + ".request.json"))
                if not isinstance(checked_request, dict):
                    raise ModelConfigurationError("model_preflight_required")
                original = command(checked_request.get("command"))
                checked = result(self.root, selected["check_run_id"], selected["check_request_id"])
                if (original["action"] != "model-check" or checked["status"] != "succeeded"
                        or not isinstance(checked.get("result"), dict)
                        or original["expected_sha256"] != checked["result"].get("weights_sha256")
                        or Path(original["path"]).resolve() != Path(checked["result"].get("source_path", "")).resolve()):
                    raise ModelConfigurationError("model_preflight_required")
                activated = HostModels(self.launch_root).register(self.owner_id, selected, checked["result"],
                    runtime_provider=runtime_identity, operation_id=request_id, run_id=self.run_id)
                mark_restart_required(str(self.root))
                return dict(activated, restart_required=True)
            if selected["action"] == "backup":
                archive = create_workspace_backup(str(self.root), purpose="host_control",
                    settings=self.settings_provider() if self.settings_provider else None)
                return dict(archive=str(archive), sha256=file_digest(archive))
            if selected["action"] == "restore":
                from .host_restore import restore_and_activate
                return restore_and_activate(self.root, self.launch_root, self.owner_id, selected, request_id,
                    self.settings_provider() if self.settings_provider else None,
                    require_current=self.require_current_workspace)
            if selected["action"] == "relocate":
                from .host_restore import relocate_and_activate
                return relocate_and_activate(self.root, self.launch_root, self.owner_id, selected, request_id,
                    self.settings_provider() if self.settings_provider else None,
                    require_current=self.require_current_workspace)
            details = inspect_workspace_backup(selected["archive"])
            manifest = details["manifest"]
            return dict(sha256=details["sha256"], database_version=manifest["database_version"],
                        counts=manifest["counts"], contains_api_key=manifest["contains_api_key"])

    def _handle(self, request_id, request):
        if (not isinstance(request, dict) or set(request) != {"format", "run_id", "request_id", "command"}
                or type(request["format"]) is not int or request["format"] != 1
                or request["run_id"] != self.run_id or request["request_id"] != request_id):
            raise HostControlError("Invalid host request envelope")
        response = dict(format=1, run_id=self.run_id, request_id=request_id, request_sha256=checksum(request))
        try:
            response.update(status="succeeded", result=self._execute(request["command"], request_id))
        except MaintenanceError:
            response.update(status="failed", code="maintenance_conflict")
        except ModelCheckError as exc:
            response.update(status="failed", code=exc.code)
        except ModelConfigurationError as exc:
            response.update(status="failed", code=exc.code)
        except WorkspaceUpgradeRequired as exc:
            response.update(status="failed", code="workspace_upgrade_required", message=str(exc))
        except BackupError:
            response.update(status="failed", code="backup_validation_failed")
        except (HostControlError, ValueError, OSError, sqlite3.Error):
            response.update(status="failed", code="host_operation_failed")
        return response

    def _run(self):
        while not self._stop.is_set():
            try:
                for path in self.folder.glob("*.request.json"):
                    if self._stop.is_set():
                        return
                    request_id = path.name.removesuffix(".request.json")
                    if not valid_id(request_id) or request_id in self._seen:
                        continue
                    response_path = control_path(self.folder, request_id + ".response.json")
                    if response_path.exists():
                        self._seen.add(request_id)
                        continue
                    try:
                        private_directory(self.folder)
                        response = self._handle(request_id, read_json(control_path(self.folder, path.name)))
                    except (OSError, ValueError, TypeError, KeyError):
                        logger.warning("Rejected invalid host-control request")
                        self._seen.add(request_id)
                        continue
                    publish(response_path, response)
                    self._seen.add(request_id)
                    if self._stop.is_set():
                        return
            except Exception:
                logger.exception("Host-control mailbox unavailable")
                self._retire_marker()
                return
            self._stop.wait(0.25)
