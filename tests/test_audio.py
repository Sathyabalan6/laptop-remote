"""Unit tests for the audio subsystem and thread safety."""

import threading

import pytest

from laptop_remote.core import audio


@pytest.fixture(autouse=True)
def simulated_audio(monkeypatch):
    # The unit suite must not change the developer's real speakers.
    state = {"volume": 50, "muted": False}
    monkeypatch.setattr(audio, 'IS_WINDOWS', True)
    monkeypatch.setattr(audio, '_get_volume_windows', lambda: dict(state))
    def set_level(pct):
        state["volume"] = pct
        return True
    def toggle():
        state["muted"] = not state["muted"]
        return True
    monkeypatch.setattr(audio, '_set_volume_windows', set_level)
    monkeypatch.setattr(audio, '_toggle_mute_windows', toggle)


class TestAudioControls:
    def test_get_volume_structure(self):
        vol_info = audio.get_volume()
        assert isinstance(vol_info, dict)
        assert "volume" in vol_info
        assert "muted" in vol_info
        assert 0 <= vol_info["volume"] <= 150
        assert isinstance(vol_info["muted"], bool)

    def test_set_volume_clamping(self):
        res_high = audio.set_volume(150)
        assert res_high["volume"] == 100

        res_low = audio.set_volume(-20)
        assert res_low["volume"] == 0

        res_mid = audio.set_volume(42)
        assert res_mid["volume"] == 42

    def test_set_volume_type_coercion(self):
        res_str = audio.set_volume("75")
        assert res_str["volume"] == 75

        res_float = audio.set_volume(33.7)
        assert res_float["volume"] == 34

        # Garbage value falls back to previous volume without crashing
        res_invalid = audio.set_volume("invalid_volume")
        assert res_invalid["volume"] == 34

    def test_toggle_mute(self):
        initial = audio.get_volume()["muted"]
        toggled = audio.toggle_mute()
        assert toggled["muted"] == (not initial)

        # Restore original state
        restored = audio.toggle_mute()
        assert restored["muted"] == initial

    def test_concurrent_audio_access(self):
        """Verify thread safety with audio_lock under concurrent updates."""
        errors = []

        def worker(vol):
            try:
                for _ in range(20):
                    audio.set_volume(vol)
                    info = audio.get_volume()
                    assert 0 <= info["volume"] <= 100
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(v,)) for v in (10, 30, 50, 70, 90)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors


class TestAudioPlatformParsers:
    def test_linux_wpctl_parse_and_timeout(self, monkeypatch):
        calls = []

        def fake_check_output(cmd, **kwargs):
            calls.append((cmd, kwargs.get("timeout")))
            return b"Volume: 0.65 [MUTED]\n"

        monkeypatch.setattr(audio.shutil, "which", lambda name: "/usr/bin/wpctl" if name == "wpctl" else None)
        monkeypatch.setattr(audio.subprocess, "check_output", fake_check_output)

        assert audio._get_volume_linux() == {"volume": 65, "muted": True}
        assert calls[0][1] == audio._SUBPROCESS_TIMEOUT

    def test_linux_amixer_parse_and_timeout(self, monkeypatch):
        calls = []

        def fake_check_output(cmd, **kwargs):
            calls.append((cmd, kwargs.get("timeout")))
            return b"Mono: Playback 40 [40%] [on]\n"

        monkeypatch.setattr(audio.shutil, "which", lambda name: "/usr/bin/amixer" if name == "amixer" else None)
        monkeypatch.setattr(audio.subprocess, "check_output", fake_check_output)

        assert audio._get_volume_linux() == {"volume": 40, "muted": False}
        assert calls[0][1] == audio._SUBPROCESS_TIMEOUT

    def test_linux_pactl_parse_and_timeout(self, monkeypatch):
        calls = []

        def fake_check_output(cmd, **kwargs):
            calls.append((cmd, kwargs.get("timeout")))
            if "get-sink-mute" in cmd:
                return b"Mute: yes\n"
            return b"Volume: front-left: 32768 /  50% / -18.06 dB\n"

        monkeypatch.setattr(audio.shutil, "which", lambda name: "/usr/bin/pactl" if name == "pactl" else None)
        monkeypatch.setattr(audio.subprocess, "check_output", fake_check_output)

        assert audio._get_volume_linux() == {"volume": 50, "muted": True}
        assert all(timeout == audio._SUBPROCESS_TIMEOUT for _, timeout in calls)

    def test_mac_osascript_parse_and_timeout(self, monkeypatch):
        calls = []

        def fake_check_output(cmd, **kwargs):
            calls.append((cmd, kwargs.get("timeout")))
            return b"72\n" if "output volume" in cmd[2] else b"false\n"

        monkeypatch.setattr(audio.subprocess, "check_output", fake_check_output)

        assert audio._get_volume_mac() == {"volume": 72, "muted": False}
        assert all(timeout == audio._SUBPROCESS_TIMEOUT for _, timeout in calls)
