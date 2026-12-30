"""Unit tests for LaserOverlay platform selection and mocked Tk controls."""

from unittest.mock import MagicMock

from laptop_remote.core import overlay as overlay_mod


class _FakeRoot:
    def __init__(self):
        self.shown = 0
        self.hidden = 0

    def after(self, _delay, fn):
        fn()

    def deiconify(self):
        self.shown += 1

    def withdraw(self):
        self.hidden += 1


class _FakeCanvas:
    def __init__(self):
        self.bg = None
        self.coords_calls = []

    def config(self, bg=None):
        self.bg = bg

    def coords(self, item, x1, y1, x2, y2):
        self.coords_calls.append((item, x1, y1, x2, y2))


class TestLaserOverlay:
    def test_start_unavailable_on_non_windows_non_linux(self, monkeypatch):
        monkeypatch.setattr(overlay_mod, "IS_LINUX", False)
        monkeypatch.setattr(overlay_mod, "IS_WINDOWS", False)
        ov = overlay_mod.LaserOverlay()
        ov.start()
        assert ov.available is False

    def test_start_linux_attaches_x11_backend_when_available(self, monkeypatch):
        monkeypatch.setattr(overlay_mod, "IS_LINUX", True)
        monkeypatch.setattr(overlay_mod, "IS_WINDOWS", False)
        monkeypatch.setattr(overlay_mod.threading, "Thread", lambda **kwargs: MagicMock(start=lambda: None))

        fake_backend = MagicMock()
        fake_backend.start.return_value = True
        fake_backend.visible = True

        from laptop_remote.core import overlay_x11
        monkeypatch.setattr(overlay_x11, "X11LaserOverlay", lambda: fake_backend)

        ov = overlay_mod.LaserOverlay()
        ov.start()
        assert ov.available is True
        assert ov._x11_backend is fake_backend

    def test_tk_show_hide_move_and_blackout_guards(self):
        ov = overlay_mod.LaserOverlay()
        ov.root = _FakeRoot()
        ov.canvas = _FakeCanvas()
        ov.dot = "dot-1"
        ov.available = True

        ov.show()
        assert ov.visible is True
        assert ov.root.shown == 1

        ov.move(100, 200)
        assert ov.canvas.coords_calls[-1] == ("dot-1", 88, 188, 112, 212)

        ov.set_blackout(True)
        assert ov.blackout is True
        assert ov.visible is True
        assert ov.canvas.bg == "#000001"

        # show/hide are ignored while blackout is active
        shown_before = ov.root.shown
        hidden_before = ov.root.hidden
        ov.show()
        ov.hide()
        assert ov.root.shown == shown_before
        assert ov.root.hidden == hidden_before
        assert ov.visible is True

        ov.set_blackout(False)
        assert ov.blackout is False
        assert ov.visible is False
        assert ov.canvas.bg == "black"
        assert ov.root.hidden == hidden_before + 1

        ov.hide()
        assert ov.visible is False

    def test_init_with_parent_noop_off_windows(self, monkeypatch):
        monkeypatch.setattr(overlay_mod, "IS_WINDOWS", False)
        ov = overlay_mod.LaserOverlay()
        ov.init_with_parent(object())
        assert ov.root is None
        assert ov.available is False

    def test_set_blackout_noop_without_root_or_x11(self):
        ov = overlay_mod.LaserOverlay()
        ov.set_blackout(True)
        assert ov.blackout is True
        assert ov.visible is False

    def test_start_spawns_watchdog_only_once(self, monkeypatch):
        monkeypatch.setattr(overlay_mod, "IS_LINUX", True)
        monkeypatch.setattr(overlay_mod, "IS_WINDOWS", False)
        spawned = []
        monkeypatch.setattr(
            overlay_mod.threading,
            "Thread",
            lambda **kwargs: spawned.append(kwargs) or MagicMock(start=lambda: None),
        )
        fake_backend = MagicMock()
        fake_backend.start.return_value = True
        from laptop_remote.core import overlay_x11
        monkeypatch.setattr(overlay_x11, "X11LaserOverlay", lambda: fake_backend)

        ov = overlay_mod.LaserOverlay()
        ov.start()
        ov.start()
        assert len(spawned) == 1
