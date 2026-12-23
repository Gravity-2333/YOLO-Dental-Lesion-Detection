"""Optional host checks: no activation, database migration, or writer reservation."""
import os
from pathlib import Path
import socket


def inspect_workspace(origin, password_file=None, *, require_current=False):
    from src.dental_detection.launch_workspace import LaunchWorkspace
    from src.dental_detection.password_store import PasswordStore
    from src.dental_detection.api.workspace_validation import validate_api_workspace
    from src.dental_detection.upload_store import safe_managed_path

    origin = Path(origin).expanduser().resolve()
    selection = LaunchWorkspace(origin).read(create_control=False)
    root = Path(selection['active']).resolve() if selection else origin
    owner = PasswordStore(password_file).owner_id
    if selection is not None and selection['owner_id'] != owner:
        raise ValueError('Launch selection owner mismatch')
    database = safe_managed_path(root, 'workspace/workspace.sqlite3')
    if not root.is_dir() or not database.is_file():
        raise ValueError('Existing migrated workspace required')
    versions = validate_api_workspace(root, owner, require_current=require_current)
    return dict(name='workspace', passed=True, detail=dict(selected=str(root),
        restored_selection=selection is not None, database_version=versions[-1],
        owner_matched=True, note='只读结构与归属核查；SQLite可能创建协调文件，启动时仍须取得写锁并重新验证。'))


def inspect_transport(host, port, *, transport='loopback-http', allowed_clients=()):
    from src.dental_detection.api.config import ApiConfig
    config = ApiConfig(host=host, port=port, transport=transport, allowed_clients=allowed_clients)
    return dict(name='transport', passed=True, detail=dict(transport=config.transport,
                origin=config.origin, allowed_clients=list(config.allowed_clients),
                secure_cookies=config.secure_cookies, proxy_headers_trusted=False))


def inspect_port(host, port, *, transport='loopback-http', allowed_clients=()):
    from src.dental_detection.api.config import ApiConfig
    config = ApiConfig(host=host, port=port, transport=transport, allowed_clients=allowed_clients)
    family = socket.AF_INET6 if ':' in config.host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        if os.name == 'nt':
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((config.host, port))
    return dict(name='port', passed=True,
        detail=f'{host}:{port} 当前可绑定；未监听或保留端口，启动仍可能遇到竞争。')


def inspect_tls(origin, password_file, certfile, keyfile, cafile, host, port, allowed_clients):
    from src.dental_detection.tls_host import prepare_host_tls
    inspect_transport(host, port, transport='lan-https', allowed_clients=allowed_clients)
    # Resolve and validate the same active workspace/owner before checking whether
    # the key is outside both the original and restored workspace roots.
    selected = inspect_workspace(origin, password_file)['detail']['selected']
    _, details = prepare_host_tls(certfile, keyfile, cafile, host, workspaces=(origin, selected))
    return dict(name='tls', passed=True, detail=details)


def inspect_models(origin, password_file=None):
    from src.dental_detection.password_store import PasswordStore
    from src.dental_detection.host_models import HostModels
    from src.dental_detection.model_runtime import runtime_identity
    from src.dental_detection.host_control_files import checksum
    from src.dental_detection.services.model_catalog import ModelCatalogService

    owner = PasswordStore(password_file).owner_id
    selection = HostModels(origin).selection(owner, create_control=False)
    identity = runtime_identity()
    catalog = ModelCatalogService(registry=selection.registry, default_name=selection.default_name,
        runtime_provider=lambda: identity).list()
    default = next((item for item in catalog.items if item.model_id == catalog.default_model_id), None)
    return dict(name='models', passed=bool(default and default.available and all(item.available for item in catalog.items)),
        detail=dict(configuration_revision=selection.revision, default_model_id=catalog.default_model_id,
            runtime_sha256=checksum(identity), models=[dict(model_id=item.model_id,
                available=item.available, reason=item.unavailable_code) for item in catalog.items],
            note='仅登记/文件摘要/运行库身份核查，未加载权重或执行CPU/CUDA推理；缺模型不代表历史结果不可读。'))
