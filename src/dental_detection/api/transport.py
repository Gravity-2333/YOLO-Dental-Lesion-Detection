"""Explicit local transport and source-network rules; never trust proxy headers."""
from ipaddress import ip_address, ip_network


LOCAL_NETWORKS = tuple(ip_network(value) for value in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16',
    '127.0.0.0/8', 'fc00::/7', 'fe80::/10', '::1/128'))


def local_address(value):
    if not isinstance(value, str) or '%' in value:
        raise ValueError('Use an explicit unscoped local IP address')
    address = ip_address(value)
    if not any(address.version == network.version and address in network for network in LOCAL_NETWORKS):
        raise ValueError('Public, wildcard and reserved listening addresses are not allowed')
    return address


def source_networks(values):
    if not isinstance(values, tuple) or not values or len(values) > 32:
        raise ValueError('LAN requires one through 32 explicit source networks')
    networks = []
    for value in values:
        if not isinstance(value, str) or '%' in value:
            raise ValueError('Invalid source network')
        network = ip_network(value, strict=True)
        if not any(network.version == scope.version and network.subnet_of(scope) for scope in LOCAL_NETWORKS):
            raise ValueError('Source network must stay within local address space')
        if network in networks:
            raise ValueError('Duplicate source network')
        networks.append(network)
    return tuple(networks)


def request_allowed(request, config):
    if config.transport in ('lan-http', 'lan-https'):
        try:
            source = ip_address(request.client.host) if request.client else None
        except ValueError:
            return False
        if source is None or not any(source.version == network.version and source in network
                                     for network in config.client_networks):
            return False
    host = request.headers.get('host', '').lower()
    origins = request.headers.getlist('origin')
    return (request.url.scheme == config.scheme and len(request.headers.getlist('host')) == 1
            and host in config.authorities and len(origins) <= 1
            and (not origins or origins[0] == config.origin)
            and (request.method in {'GET', 'HEAD', 'OPTIONS'} or origins == [config.origin]))
