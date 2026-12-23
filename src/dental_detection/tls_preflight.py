"""Offline server TLS proof using public SSL APIs, without opening a socket."""
from hashlib import sha256
from ipaddress import ip_address
from pathlib import Path
import ssl
import stat


class TlsPreflightError(ValueError):
    pass


def _pem_file(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise TlsPreflightError('TLS files require absolute paths')
    for parent in (path, *path.parents):
        info = parent.lstat()
        if parent.is_symlink() or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            raise TlsPreflightError('Linked TLS files are not supported')
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 1024 * 1024:
        raise TlsPreflightError('TLS file is empty, oversized or not a regular file')
    return path


def _handshake(server_context, client_context, hostname):
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    peer_incoming, peer_outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    server = server_context.wrap_bio(incoming, outgoing, server_side=True)
    client = client_context.wrap_bio(peer_incoming, peer_outgoing, server_side=False, server_hostname=hostname)
    server_done = client_done = False
    # No sockets, retries or external I/O. Bound the number of protocol exchanges.
    for _ in range(32):
        if not client_done:
            try:
                client.do_handshake()
                client_done = True
            except ssl.SSLWantReadError:
                pass
        if peer_outgoing.pending:
            incoming.write(peer_outgoing.read())
        if not server_done:
            try:
                server.do_handshake()
                server_done = True
            except ssl.SSLWantReadError:
                pass
        if outgoing.pending:
            peer_incoming.write(outgoing.read())
        if server_done and client_done:
            return client
    raise TlsPreflightError('TLS proof did not finish within the bounded exchange count')


def inspect_tls_certificate(certfile, keyfile, cafile, host):
    """Verify supplied trust chain, time, key pair and mandatory IP/localhost SAN.

    This does not establish that a device trusts the CA, check ACLs or issue a
    certificate. The caller must use this loaded context, or revalidate on load.
    """
    address = ip_address(host)
    if address.is_unspecified or address.is_multicast or '%' in host:
        raise TlsPreflightError('An explicit unscoped unicast IP is required')
    certificate, key, ca = (_pem_file(value) for value in (certfile, keyfile, cafile))
    # Compare public files before/after loading; private key material is never
    # returned, hashed into a receipt, logged, or copied by this operation.
    cert_before, ca_before = certificate.read_bytes(), ca.read_bytes()
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(str(certificate), str(key), password=lambda: '')
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.minimum_version = ssl.TLSVersion.TLSv1_2
    client.hostname_checks_common_name = False
    client.load_verify_locations(cadata=ca_before.decode('ascii'))
    if ca_before.count(b'-----BEGIN CERTIFICATE-----') != 1 or len(client.get_ca_certs()) != 1:
        raise TlsPreflightError('Supply one CA certificate, not a leaf or mixed trust bundle')
    connection = _handshake(server, client, str(address))
    peer = connection.getpeercert()
    if peer['issuer'] == peer['subject']:
        raise TlsPreflightError('Use a CA-issued server certificate, not a self-issued leaf')
    alternatives = peer.get('subjectAltName', ())
    ips = {ip_address(value) for kind, value in alternatives if kind == 'IP Address'}
    names = {value.lower() for kind, value in alternatives if kind == 'DNS'}
    if address not in ips or 'localhost' not in names:
        raise TlsPreflightError('Certificate SAN must contain the selected IP and localhost')
    # OpenSSL also validates localhost, not just the decoded SAN spelling.
    _handshake(server, client, 'localhost')
    if certificate.read_bytes() != cert_before or ca.read_bytes() != ca_before:
        raise TlsPreflightError('Public certificate files changed during validation')
    details = dict(passed=True, scope='offline TLS handshake against supplied CA', host=str(address),
                   certificate_sha256=sha256(connection.getpeercert(binary_form=True)).hexdigest(),
                   ca_file_sha256=sha256(ca_before).hexdigest(), tls_version=connection.version(),
                   not_before=peer['notBefore'], not_after=peer['notAfter'],
                   ip_and_localhost_san=True, socket_opened=False,
                   not_checked=['device trust', 'private-key ACL', 'CA issuance/storage',
                                'network/firewall', 'revocation', 'running-server certificate expiry'])
    return server, details
