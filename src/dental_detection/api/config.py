from dataclasses import dataclass, field
from .transport import local_address, source_networks


@dataclass(frozen=True)
class ApiConfig:
    """Loopback HTTP by default; LAN requires explicit local source networks."""
    host: str = "127.0.0.1"
    port: int = 8001
    workers: int = 1
    frontend_dist: str | None = None
    host_control: bool = False
    launch_workspace: str | None = None
    transport: str = 'loopback-http'
    allowed_clients: tuple[str, ...] = ()
    require_current_workspace: bool = False
    client_networks: tuple = field(init=False, default=(), repr=False)

    def __post_init__(self):
        if self.transport not in ('loopback-http', 'lan-http', 'lan-https'):
            raise ValueError('Unknown API transport')
        if self.transport == 'loopback-http':
            if self.host not in ("127.0.0.1", "::1") or self.allowed_clients != ():
                raise ValueError('HTTP requires loopback without LAN source configuration')
        else:
            address = local_address(self.host)
            object.__setattr__(self, 'host', str(address))
            networks = source_networks(self.allowed_clients)
            if not any(address.version == network.version and address in network for network in networks):
                raise ValueError('Allow the selected host address for local access')
            object.__setattr__(self, 'client_networks', networks)
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("Invalid API port")
        if type(self.workers) is not int or self.workers != 1:
            raise ValueError("API requires exactly one worker")
        if type(self.host_control) is not bool:
            raise ValueError("Host-control selection must be a boolean")
        if type(self.require_current_workspace) is not bool:
            raise ValueError("Current workspace requirement must be a boolean")
        if self.launch_workspace is not None and not isinstance(self.launch_workspace, str):
            raise ValueError("Launch workspace must be a host path")

    @property
    def scheme(self):
        return 'https' if self.transport == 'lan-https' else 'http'

    @property
    def secure_cookies(self):
        return self.transport == 'lan-https'

    @property
    def authorities(self):
        host = f'[{self.host}]' if ':' in self.host else self.host
        full = f'{host}:{self.port}'
        default = 443 if self.secure_cookies else 80
        return (host, full) if self.port == default else (full,)

    @property
    def origin(self):
        return f'{self.scheme}://{self.authorities[0]}'
