"""Network interface discovery, IP resolution, and SSL context generation."""

import contextlib
import datetime
import ipaddress
import os
import socket
import tempfile
import ssl

from .config import get_executable_dir, get_user_data_dir
from .logger import logger


def get_local_ip():
    """Resolve the host machine's primary local area network (LAN) IPv4 address."""
    def _usable(ip):
        if not ip:
            return False
        return not ip.startswith(('127.', '169.254.', '0.', '255.'))

    # Prefer the OS-selected default route; UDP connect sends no packets.
    for target in ('8.8.8.8', '10.255.255.255'):
        with contextlib.suppress(OSError):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((target, 1))
                ip = sock.getsockname()[0]
                if _usable(ip):
                    return ip

    # Fall back to interfaces for offline/hotspot-only environments.
    with contextlib.suppress(Exception):
        import ifaddr
        for adapter in ifaddr.get_adapters():
            for ip_info in adapter.ips:
                ip = ip_info.ip
                if isinstance(ip, str) and _usable(ip):
                    return ip

    with contextlib.suppress(Exception):
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET, socket.SOCK_DGRAM):
            ip = info[4][0]
            if _usable(ip):
                return ip

    return '127.0.0.1'


def get_cert_paths():
    """Get persistent paths for auto-generated SSL certificates."""
    try:
        exec_dir = get_executable_dir()
        proj_marker = os.path.join(exec_dir, 'pyproject.toml')
        if os.path.exists(proj_marker) and os.access(exec_dir, os.W_OK):
            cert_dir = os.path.join(exec_dir, '.certs')
        else:
            cert_dir = os.path.join(get_user_data_dir(), 'certs')
        os.makedirs(cert_dir, exist_ok=True)
    except OSError as e:
        logger.debug(f"Error preparing certificate directory: {e}")
        cert_dir = os.path.join(get_user_data_dir(), 'certs')
        with contextlib.suppress(OSError):
            os.makedirs(cert_dir, exist_ok=True)
    return os.path.join(cert_dir, 'cert.pem'), os.path.join(cert_dir, 'key.pem')


def setup_ssl_context(cert_file=None, key_file=None, ip=None):
    """Validate explicit certificates or generate a persistent IP/mDNS SAN certificate."""
    if cert_file or key_file:
        if not cert_file or not key_file:
            raise ValueError("Both --ssl-cert and --ssl-key are required")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        return cert_file, key_file

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    address = ipaddress.ip_address(ip or get_local_ip())
    cert_path, key_path = get_cert_paths()
    now = datetime.datetime.now(datetime.timezone.utc)
    names = [x509.DNSName('remotedeck.local'), x509.DNSName('localhost'),
             x509.IPAddress(address), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]
    try:
        with open(cert_path, 'rb') as f:
            existing = x509.load_pem_x509_certificate(f.read())
        san = existing.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if all(name in san for name in names) and existing.not_valid_after_utc > now:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert_path, key_path)
            with contextlib.suppress(OSError):
                os.chmod(key_path, 0o600)
            return cert_path, key_path
    except (OSError, ValueError, x509.ExtensionNotFound):
        pass

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'remotedeck.local')])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .sign(key, hashes.SHA256())
    )
    for path, content in (
        (key_path, key.private_bytes(serialization.Encoding.PEM,
                                    serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())),
        (cert_path, cert.public_bytes(serialization.Encoding.PEM)),
    ):
        fd, temp = tempfile.mkstemp(dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(content)
            os.replace(temp, path)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(temp)
    return cert_path, key_path
