"""Unit tests for local IP resolution and TLS context validation."""

from types import SimpleNamespace

import pytest

from laptop_remote.core import network


class TestGetLocalIP:
    def test_prefers_udp_route_ip(self, monkeypatch):
        class FakeSocket:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def connect(self, target):
                return None

            def getsockname(self):
                return ("192.168.1.55", 0)

        monkeypatch.setattr(network.socket, "socket", FakeSocket)
        assert network.get_local_ip() == "192.168.1.55"

    def test_falls_back_to_loopback_when_offline(self, monkeypatch):
        class FailingSocket:
            def __init__(self, *args, **kwargs):
                raise OSError("network down")

        monkeypatch.setattr(network.socket, "socket", FailingSocket)
        monkeypatch.setattr(network.socket, "getaddrinfo", lambda *a, **k: [])
        import sys
        monkeypatch.setitem(sys.modules, "ifaddr", SimpleNamespace(get_adapters=lambda: []))

        assert network.get_local_ip() == "127.0.0.1"


class TestSetupSSLContext:
    def test_rejects_cert_without_key(self):
        with pytest.raises(ValueError, match="Both --ssl-cert and --ssl-key"):
            network.setup_ssl_context(cert_file="only-cert.pem")

    def test_rejects_key_without_cert(self):
        with pytest.raises(ValueError, match="Both --ssl-cert and --ssl-key"):
            network.setup_ssl_context(key_file="only-key.pem")
