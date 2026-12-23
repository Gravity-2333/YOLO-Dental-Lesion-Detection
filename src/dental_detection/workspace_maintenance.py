from __future__ import annotations

from contextlib import contextmanager
from functools import wraps
from threading import RLock, Lock, get_ident


# A single local backend publishes files and database records under this barrier.
PERSISTENCE_LOCK = RLock()
_STATE_LOCK = Lock()
_restart_target = ""
_active_operations = 0
_maintenance_owner = None


class MaintenanceError(ValueError):
    pass


def require_idle():
    # Caller holds PERSISTENCE_LOCK for the complete maintenance operation.
    with _STATE_LOCK:
        if _active_operations:
            raise MaintenanceError("任务仍在执行，请等待完成或取消后续项后再维护。")


@contextmanager
def background_operation():
    global _active_operations
    require_writable()
    with PERSISTENCE_LOCK:
        require_writable()
        with _STATE_LOCK:
            _active_operations += 1
    try:
        yield
    finally:
        with _STATE_LOCK:
            _active_operations -= 1


@contextmanager
def claimed_operation(claim):
    """Claim and reserve the operation before releasing the persistence lock."""
    global _active_operations
    with persistence_guard(write=True):
        execution = claim()
        if execution is not None:
            with _STATE_LOCK:
                _active_operations += 1
    try:
        yield execution
    finally:
        if execution is not None:
            with _STATE_LOCK:
                _active_operations -= 1


@contextmanager
def host_maintenance():
    """In-process host-control primitive, never an ordinary browser capability.

    Ownership is restricted to this thread; nested internal persistence calls
    stay legal while concurrent business writers fail before waiting on I/O.
    The IPC adapter must authenticate the host before entering this context.
    """
    global _maintenance_owner
    if not PERSISTENCE_LOCK.acquire(blocking=False):
        raise MaintenanceError("工作区正在提交数据，请稍后再维护。")
    entered = False
    try:
        require_writable()
        require_idle()
        with _STATE_LOCK:
            if _maintenance_owner is not None:
                raise MaintenanceError("已有主机维护操作。")
            _maintenance_owner = get_ident()
            entered = True
        yield
    finally:
        if entered:
            with _STATE_LOCK:
                _maintenance_owner = None
        PERSISTENCE_LOCK.release()


def require_writable() -> None:
    with _STATE_LOCK:
        if _restart_target:
            raise MaintenanceError("主机配置已更新，请关闭并重新启动应用后再保存或修改数据。")
        if _maintenance_owner is not None and _maintenance_owner != get_ident():
            raise MaintenanceError("工作区正在主机维护，请结束后再重新提交。")


@contextmanager
def persistence_guard(*, write: bool = False):
    if write:
        require_writable()
    with PERSISTENCE_LOCK:
        if write:
            require_writable()
        yield


def mark_restart_required(target: str) -> None:
    global _restart_target
    with PERSISTENCE_LOCK, _STATE_LOCK:
        _restart_target = target


def restart_target() -> str:
    with _STATE_LOCK:
        return _restart_target


def public_status() -> dict:
    """Read status without waiting for the host's long persistence operation."""
    with _STATE_LOCK:
        return dict(active_operations=_active_operations, restart_required=bool(_restart_target),
                    host_controls_only=True, maintenance_active=_maintenance_owner is not None)


def persistent_write(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        with persistence_guard(write=True):
            return function(*args, **kwargs)
    return guarded


def ui_persistent_write(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        try:
            with persistence_guard(write=True):
                return function(*args, **kwargs)
        except MaintenanceError as exc:
            import gradio as gr
            raise gr.Error(str(exc)) from exc
    return guarded
