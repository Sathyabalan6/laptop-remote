"""Unit tests for mDNS discovery, preset caching, and the preset monitor loop."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from laptop_remote.server import discovery


class TestMDNS:
    def test_register_returns_none_when_zeroconf_unavailable(self, monkeypatch):
        monkeypatch.setattr(discovery, "HAS_ZEROCONF", False)
        assert discovery.register_mdns("192.168.1.10", 5000, False, "http://remotedeck.local:5000") == (None, None)

    def test_register_and_unregister_http_and_https(self, monkeypatch):
        captured = {}

        class FakeServiceInfo:
            def __init__(self, stype, name, **kwargs):
                captured["stype"] = stype
                captured["name"] = name
                captured.update(kwargs)

        class FakeZeroconf:
            def __init__(self):
                self.registered = None
                self.unregistered = None
                self.closed = False

            def register_service(self, info):
                self.registered = info

            def unregister_service(self, info):
                self.unregistered = info

            def close(self):
                self.closed = True

        monkeypatch.setattr(discovery, "HAS_ZEROCONF", True)
        monkeypatch.setattr(discovery, "ServiceInfo", FakeServiceInfo)
        monkeypatch.setattr(discovery, "Zeroconf", FakeZeroconf)

        zc, info = discovery.register_mdns("192.168.1.20", 5443, True, "https://remotedeck.local:5443")
        assert zc is not None and zc.registered is info
        assert captured["stype"] == "_https._tcp.local."
        assert captured["name"] == "Laptop Remote._https._tcp.local."
        assert captured["server"] == "remotedeck.local."
        assert captured["port"] == 5443

        discovery.unregister_mdns(zc, info)
        assert zc.unregistered is info
        assert zc.closed is True

    def test_register_handles_exception(self, monkeypatch):
        def boom():
            raise OSError("multicast disabled")

        monkeypatch.setattr(discovery, "HAS_ZEROCONF", True)
        monkeypatch.setattr(discovery, "Zeroconf", boom)
        assert discovery.register_mdns("192.168.1.20", 5000, False, "http://remotedeck.local:5000") == (None, None)

    def test_unregister_noop_when_missing(self, monkeypatch):
        monkeypatch.setattr(discovery, "HAS_ZEROCONF", True)
        discovery.unregister_mdns(None, None)


class TestCachedPreset:
    def test_caches_within_max_age_and_refreshes_after(self, monkeypatch):
        calls = []
        clock = SimpleNamespace(now=100.0)
        monkeypatch.setattr(discovery, "_cached_preset", None)
        monkeypatch.setattr(discovery, "_cached_preset_time", 0.0)
        monkeypatch.setattr(discovery.time, "monotonic", lambda: clock.now)

        def fake_detect():
            calls.append(1)
            return "vlc" if len(calls) == 1 else "youtube_hotstar"

        monkeypatch.setattr(discovery, "detect_active_preset", fake_detect)

        assert discovery.get_cached_preset(max_age=4.0) == "vlc"
        clock.now = 102.0
        assert discovery.get_cached_preset(max_age=4.0) == "vlc"
        assert len(calls) == 1

        clock.now = 105.0
        assert discovery.get_cached_preset(max_age=4.0) == "youtube_hotstar"
        assert len(calls) == 2

    def test_returns_stale_cache_on_detection_error(self, monkeypatch):
        monkeypatch.setattr(discovery, "_cached_preset", "vlc")
        monkeypatch.setattr(discovery, "_cached_preset_time", 0.0)
        monkeypatch.setattr(discovery, "detect_active_preset", MagicMock(side_effect=RuntimeError("no xprop")))
        assert discovery.get_cached_preset() == "vlc"


class TestPresetMonitor:
    def test_broadcasts_preset_and_battery_changes(self, monkeypatch):
        class StopMonitor(BaseException):
            pass

        emitted = []
        sleeps = []

        monkeypatch.setattr(discovery.client_connected_event, "wait", lambda: None)
        monkeypatch.setattr(discovery, "prune_revoked_sids", lambda: None)
        monkeypatch.setattr(discovery, "active_authorized_sids", {"sid-1"})
        monkeypatch.setattr(discovery, "detect_active_preset", lambda: "vlc")
        monkeypatch.setattr(discovery, "get_battery_percent", lambda: 88)
        monkeypatch.setattr(discovery, "broadcast_authorized", lambda event, payload: emitted.append((event, payload)))

        def fake_sleep(_sec):
            sleeps.append(_sec)
            if len(sleeps) >= 2:
                raise StopMonitor

        monkeypatch.setattr(discovery.time, "sleep", fake_sleep)

        with pytest.raises(StopMonitor):
            discovery.preset_monitor()

        assert ("preset_changed", {"preset": "vlc"}) in emitted
        assert ("battery_update", {"battery": 88}) in emitted
