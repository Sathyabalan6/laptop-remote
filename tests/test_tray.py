"""Unit tests for the cross-platform system tray manager."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from laptop_remote.core import tray as tray_mod


def _fake_pystray():
    menu_items = []

    class FakeMenuItem:
        def __init__(self, text, action=None, default=False):
            self.text = text
            self.action = action
            self.default = default
            menu_items.append(self)

    class FakeMenu:
        SEPARATOR = object()

        def __init__(self, *items):
            self.items = items

    class FakeIcon:
        def __init__(self, name, icon, title, menu):
            self.name = name
            self.icon = icon
            self.title = title
            self.menu = menu
            self.notifications = []
            self.stopped = False

        def run(self):
            return None

        def notify(self, message, title=None):
            self.notifications.append((title, message))

        def stop(self):
            self.stopped = True

    return SimpleNamespace(Menu=FakeMenu, MenuItem=FakeMenuItem, Icon=FakeIcon), menu_items


class TestSystemTrayManager:
    def test_start_returns_false_when_pystray_unavailable(self, monkeypatch):
        monkeypatch.setattr(tray_mod, "HAS_PYSTRAY", False)
        mgr = tray_mod.SystemTrayManager()
        assert mgr.start() is False
        assert mgr.is_running is False

    def test_start_stop_and_branding(self, monkeypatch):
        from PIL import Image, ImageDraw, ImageFont

        fake_pystray, menu_items = _fake_pystray()
        monkeypatch.setattr(tray_mod, "HAS_PYSTRAY", True)
        monkeypatch.setattr(tray_mod, "pystray", fake_pystray, raising=False)
        monkeypatch.setattr(tray_mod, "Image", Image, raising=False)
        monkeypatch.setattr(tray_mod, "ImageDraw", ImageDraw, raising=False)
        monkeypatch.setattr(tray_mod, "ImageFont", ImageFont, raising=False)

        mgr = tray_mod.SystemTrayManager()
        img_active = mgr._create_icon_image(active=True)
        img_inactive = mgr._create_icon_image(active=False)
        assert img_active.size == (64, 64)
        assert img_inactive.size == (64, 64)

        assert mgr.start() is True
        assert mgr.is_running is True
        assert mgr.icon.name == "laptop_remote"
        assert "Laptop Remote" in mgr.icon.title
        assert any("Laptop Remote" in item.text for item in menu_items)
        assert all("Remote Deck" not in item.text for item in menu_items)

        # Second start() is idempotent
        assert mgr.start() is True

        icon = mgr.icon
        mgr.stop()
        assert icon.stopped is True
        assert mgr.icon is None
        assert mgr.is_running is False

    def test_tray_callbacks(self, monkeypatch):
        fake_pystray, _ = _fake_pystray()
        monkeypatch.setattr(tray_mod, "HAS_PYSTRAY", True)
        monkeypatch.setattr(tray_mod, "pystray", fake_pystray, raising=False)

        copied = []
        opened = []
        events = []

        import sys
        monkeypatch.setitem(sys.modules, "pyperclip", SimpleNamespace(copy=copied.append))
        monkeypatch.setattr(tray_mod.webbrowser, "open", opened.append)

        mgr = tray_mod.SystemTrayManager(
            get_state_cb=lambda: {"url": "http://192.168.1.5:5000"},
            on_show_gui_cb=lambda: events.append("show"),
            regenerate_pin_cb=lambda: "112233",
            revoke_cb=lambda: events.append("revoke"),
            quit_cb=lambda: events.append("quit"),
        )
        mgr.icon = MagicMock()
        mgr.is_running = True

        mgr._on_show_info(mgr.icon, None)
        mgr._on_copy_url(mgr.icon, None)
        mgr._on_open_browser(mgr.icon, None)
        mgr._on_regen_pin(mgr.icon, None)
        mgr._on_revoke(mgr.icon, None)
        mgr._on_quit(mgr.icon, None)

        assert copied == ["http://192.168.1.5:5000"]
        assert opened == ["http://192.168.1.5:5000"]
        assert events == ["show", "revoke", "quit"]
        assert mgr.is_running is False
