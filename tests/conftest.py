"""Keep test sessions and OS input hardware isolated from the developer's laptop."""

from unittest.mock import MagicMock

import pytest

from laptop_remote.core import auth
import laptop_remote.core.input as inp_mod


@pytest.fixture(autouse=True)
def isolated_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, '_get_sessions_file_path', lambda: str(tmp_path / 'sessions.json'))
    monkeypatch.setattr(auth, 'VALID_TOKENS', set())
    monkeypatch.setattr(auth, 'PAIRED_SESSIONS', {})
    monkeypatch.setattr(auth, '_control_limits', {})
    auth.reset_rate_limits()
    yield
    auth.reset_rate_limits()


@pytest.fixture(autouse=True)
def _protect_host_desktop(monkeypatch):
    """Prevent unmocked pyautogui or Wayland subprocess calls from touching the real desktop."""
    mock_pg = MagicMock()
    mock_pg.position.return_value = (960, 540)
    mock_pg.size.return_value = (1920, 1080)
    monkeypatch.setattr(inp_mod, "pyautogui", mock_pg)
    monkeypatch.setattr(inp_mod, "_get_pyautogui", lambda: mock_pg)
    monkeypatch.setattr(inp_mod, "_run_wayland_tool", lambda *args, **kwargs: True)
    monkeypatch.setattr(inp_mod, "_run_wayland_tool_stdin", lambda *args, **kwargs: True)
