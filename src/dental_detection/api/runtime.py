"""Explicit host assembly and OS-backed single-writer lifetime."""
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import os

from .app import create_app
from .config import ApiConfig
from .case_backend import CaseBackend
from .patient_backend import PatientBackend
from .review_backend import LeasedReviewBackend
from ..password_store import PasswordStore
from ..login_service import LoginService
from ..task_store import TaskStore
from ..upload_store import UploadStore
from ..services.task_worker import TaskWorker
from ..services.task_preparation import TaskPreparation
from ..services.task_pipeline import DetectionPipeline
from ..services.task_publication import publish_detection
from ..services.leased_tasks import LeasedTasks
from .task_backend import TaskBackend
from .upload_backend import UploadBackend
from .asset_backend import AssetBackend
from .report_backend import ReportBackend
from .settings_backend import SettingsBackend
from ..report_store import ReportStore
from ..services.report_worker import ReportWorker
from ..services.report_renderer import ReportRenderer
from ..advice_store import AdviceStore
from ..services.advice_engine import AdviceEngine
from ..services.advice_worker import AdviceWorker
from .advice_backend import AdviceBackend
from ..settings_store import load_settings
from .conversation_backend import ConversationBackend
from ..services.versioned_conversations import VersionedConversations
from .model_backend import ModelBackend
from ..host_control import HostControlService
from .workspace_validation import validate_api_workspace
from ..launch_workspace import LaunchWorkspace
from ..host_models import HostModels
from ..model_runtime import runtime_identity, prepare_model_runtime
from ..services.model_catalog import ModelCatalogService
from ..detection_preferences import PREFERENCES_KEY
from ..services.conversation_generation import ConversationGeneration
from ..services.chat_engine import ChatEngine


class WorkspaceInUseError(RuntimeError):
    pass


@contextmanager
def workspace_process_lock(root):
    path = Path(root) / ".api-writer.lock"
    if path.is_symlink():
        raise WorkspaceInUseError("Invalid API lock file")
    with path.open("a+b") as stream:
        if path.stat().st_size == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise WorkspaceInUseError("Workspace already has an API writer") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextmanager
def api_runtime(storage_dir, config=None, *, passwords=None, settings_provider=None, credential_prompt=None, shutdown_callback=None):
    config = config or ApiConfig()
    prepare_model_runtime()
    root = Path(storage_dir).expanduser().resolve()
    if not root.is_dir() or not (root / "workspace/workspace.sqlite3").is_file():
        raise ValueError("Existing migrated workspace required")
    passwords = passwords or PasswordStore()
    owner = passwords.owner_id
    origin = Path(config.launch_workspace).expanduser().resolve() if config.launch_workspace else root
    preferences = {}
    registry = default_model_name = None
    configuration_error = False
    host_settings = settings_provider or load_settings
    ai_profile, ai_configuration_error, direct_ai_key = None, False, ""

    def host_preferences():
        # Resolve local secrets on this host; restore only whitelisted ordinary
        # preferences captured at startup, never switch a running service root.
        from ..host_ai import apply_connection
        settings = replace(host_settings(), storage_dir=str(root), **preferences)
        if ai_configuration_error:
            return replace(settings, enabled=False, api_key="", key_mode="直接 Key 值", save_api_key=False)
        return apply_connection(settings, ai_profile, direct_ai_key)

    def effective_settings():
        settings = host_preferences()
        if (root / PREFERENCES_KEY).exists():
            saved = settings_backend.store.read(owner)
            settings = replace(settings, **saved.advice.model_dump(), **saved.chat.model_dump())
        return settings

    def ordinary_chat():
        from ..schemas.settings import ChatPreferences
        settings = host_preferences()
        return {key: getattr(settings, key) for key in ChatPreferences.model_fields}

    def ordinary_advice():
        settings = host_preferences()
        return {key: getattr(settings, key) for key in ("advice_style", "custom_prompt")}

    with workspace_process_lock(root):
        versions = validate_api_workspace(root, owner, require_current=config.require_current_workspace)
        # Read launch/model selections only after excluding the previous writer,
        # which might otherwise publish a restore/registration during startup.
        if config.launch_workspace or config.host_control:
            selection = LaunchWorkspace(origin).read()
            selected = Path(selection["active"]).resolve() if selection else origin
            if selected != root or selection is not None and selection["owner_id"] != owner:
                raise ValueError("Launch selection does not match this workspace and host owner")
            preferences = selection["preferences"] if selection else {}
            try:
                models = HostModels(origin).selection(owner)
                registry, default_model_name = models.registry, models.default_name
            except (OSError, ValueError, TypeError, KeyError):
                # Keep saved snapshots readable, never silently substitute defaults.
                registry, configuration_error = {}, True
        if config.launch_workspace or config.host_control:
            from ..host_ai import HostAiConnection, resolve_direct_key
            try:
                ai_profile = HostAiConnection(origin).read(owner)
                direct_ai_key = resolve_direct_key(ai_profile, credential_prompt)
            except (OSError, ValueError, TypeError, KeyError):
                ai_configuration_error = True
        login = LoginService(passwords)
        settings_backend = SettingsBackend(root, login.sessions.leases, registry=registry, default_name=default_model_name,
            viewing_defaults={key: preferences[key] for key in ("magnifier_enabled", "show_summary", "enable_compare") if key in preferences},
            advice_defaults=ordinary_advice, chat_defaults=ordinary_chat)
        worker = report_worker = advice_worker = advice_engine = host_control = None
        chat_worker = chat_engine = None
        task_backend = upload_backend = report_backend = advice_backend = conversation_backend = None
        if versions[-1] >= 6:
            tasks = TaskStore(root)
            tasks.recover_interrupted()
            uploads = UploadStore(root)
            # Recovery never reruns accepted work; its temporary input can expire.
            uploads.cleanup(referenced=set())
            worker = TaskWorker(tasks, execute=DetectionPipeline(root, uploads, runtime_provider=runtime_identity), publish=publish_detection)
            writer = LeasedTasks(tasks, login.sessions.leases, worker,
                prepare=TaskPreparation(uploads, registry=registry, runtime_provider=runtime_identity))
            task_backend = TaskBackend(tasks, writer)
            upload_backend = UploadBackend(uploads, login.sessions.leases)
        if versions[-1] >= 7:
            reports = ReportStore(root)
            reports.recover_interrupted()
            report_worker = ReportWorker(reports, ReportRenderer(root).render)
            report_backend = ReportBackend(reports, report_worker, login.sessions.leases)
        if versions[-1] >= 8:
            advice = AdviceStore(root)
            advice.recover_interrupted()
            advice_engine = AdviceEngine(effective_settings)
            advice_worker = AdviceWorker(advice, advice_engine)
            advice_backend = AdviceBackend(advice, advice_worker, advice_engine, login.sessions.leases)
            conversations = VersionedConversations(root)
            generations = ConversationGeneration(conversations, owner)
            generations.recover_interrupted()
            chat_engine = ChatEngine(effective_settings)
            chat_worker = AdviceWorker(generations, chat_engine, name="dental-chat")
            conversation_backend = ConversationBackend(conversations, login.sessions.leases,
                generations=generations, worker=chat_worker, engine=chat_engine)
        try:
            app = create_app(config, login_service=login, patient_backend=PatientBackend(root, login.sessions.leases),
                             case_backend=CaseBackend(root, login.sessions.leases), review_backend=LeasedReviewBackend(root, login.sessions.leases),
                             task_backend=task_backend, upload_backend=upload_backend, asset_backend=AssetBackend(root),
                             report_backend=report_backend, advice_backend=advice_backend, conversation_backend=conversation_backend,
                             model_backend=ModelBackend(ModelCatalogService(registry=registry, default_name=default_model_name,
                                 runtime_provider=runtime_identity, configuration_error=configuration_error)),
                             settings_backend=settings_backend)
            if worker is not None:
                worker.start()
            if report_worker is not None:
                report_worker.start()
            if advice_worker is not None:
                advice_worker.start()
            if chat_worker is not None:
                chat_worker.start()
            if config.host_control:
                host_control = HostControlService(root, owner_id=owner, launch_root=origin, settings_provider=effective_settings,
                    ai_revision=None if ai_configuration_error else ai_profile["revision"] if ai_profile else 0,
                    shutdown_callback=shutdown_callback, login_service=login,
                    require_current_workspace=config.require_current_workspace)
                host_control.start()
            yield app
        finally:
            try:
                if host_control is not None:
                    host_control.close()
            finally:
                try:
                    if chat_worker is not None:
                        chat_worker.close()
                finally:
                    if chat_engine is not None:
                        chat_engine.clear()
                    try:
                        _close_runtime_workers(worker, report_worker, advice_worker, advice_engine, login)
                    finally:
                        direct_ai_key = ""


def _close_runtime_workers(worker, report_worker, advice_worker, advice_engine, login):
    """Stop maintenance requests before draining admitted background work."""
    try:
        try:
            try:
                if advice_worker is not None:
                    advice_worker.close()
            finally:
                if report_worker is not None:
                    report_worker.close()
        finally:
            if worker is not None:
                worker.close()
    finally:
        try:
            if advice_engine is not None:
                advice_engine.clear()
        finally:
            login.sessions.revoke_all()
