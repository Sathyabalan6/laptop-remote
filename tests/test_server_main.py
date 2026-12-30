"""Unit tests for server.main startup, tray wiring, and shutdown cleanup."""

import importlib
from types import SimpleNamespace
from unittest.mock import MagicMock

from laptop_remote.core import auth

server_main = importlib.import_module("laptop_remote.server.main")


class TestServerMain:
    def test_http_loopback_skips_mdns_and_cleans_up(self, monkeypatch, capsys):
        run_calls = []
        overlay_started = []
        mdns_register = MagicMock(return_value=(None, None))
        mdns_unregister = MagicMock()
        cleared = []

        monkeypatch.setattr(server_main.discovery, "register_mdns", mdns_register)
        monkeypatch.setattr(server_main.discovery, "unregister_mdns", mdns_unregister)
        monkeypatch.setattr(server_main.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
        monkeypatch.setattr(server_main.overlay, "start", lambda: overlay_started.append(True))
        monkeypatch.setattr(server_main.socketio, "run", lambda app, **kwargs: run_calls.append(kwargs))
        monkeypatch.setattr(server_main, "clear_authorized_sids", lambda: cleared.append(True))

        server_main.main(custom_pin="246810", name="TestBox", host="127.0.0.1", port=5055, quiet=True)

        assert auth.PAIRING_PIN == "246810"
        mdns_register.assert_not_called()
        assert overlay_started == [True]
        assert run_calls == [{
            "host": "127.0.0.1",
            "port": 5055,
            "debug": False,
            "allow_unsafe_werkzeug": True,
        }]
        assert cleared == [True]
        mdns_unregister.assert_called_once_with(None, None)
        assert "http://127.0.0.1:5055" in capsys.readouterr().out

    def test_ssl_lan_registers_mdns_and_wires_tray_callbacks(self, monkeypatch):
        fake_zc = object()
        fake_info = object()
        run_calls = []
        tray_holder = {}
        mdns_unregister = MagicMock()

        monkeypatch.setattr(server_main, "get_local_ip", lambda: "192.168.1.42")
        monkeypatch.setattr(server_main, "setup_ssl_context", lambda cert, key, ip=None: (cert or "auto.pem", key or "auto.key"))
        monkeypatch.setattr(server_main.discovery, "register_mdns", lambda *args: (fake_zc, fake_info))
        monkeypatch.setattr(server_main.discovery, "unregister_mdns", mdns_unregister)
        monkeypatch.setattr(server_main.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
        monkeypatch.setattr(server_main.overlay, "start", lambda: None)
        monkeypatch.setattr(server_main.socketio, "run", lambda app, **kwargs: run_calls.append(kwargs))
        monkeypatch.setattr(server_main, "detect_active_preset", lambda: "youtube_hotstar")

        class FakeTrayManager:
            def __init__(self, **kwargs):
                tray_holder.update(kwargs)
                self.started = False

            def start(self):
                self.started = True

        from laptop_remote.core import tray as tray_mod
        monkeypatch.setattr(tray_mod, "HAS_PYSTRAY", True)
        monkeypatch.setattr(tray_mod, "SystemTrayManager", FakeTrayManager)

        server_main.main(ssl_enabled=True, port=443, tray_enabled=True, quiet=False)

        assert run_calls[0]["ssl_context"] == ("auto.pem", "auto.key")
        mdns_unregister.assert_called_once_with(fake_zc, fake_info)

        state = tray_holder["get_state_cb"]()
        assert state["url"] == "https://192.168.1.42"
        assert state["active_profile"] == "youtube_hotstar"

        old_pin = auth.PAIRING_PIN
        new_pin = tray_holder["regenerate_pin_cb"]()
        assert len(new_pin) == 6 and new_pin.isdigit()
        assert auth.PAIRING_PIN == new_pin
        assert old_pin is not None

        tray_holder["revoke_cb"]()
        assert len(auth.PAIRING_PIN) == 6
