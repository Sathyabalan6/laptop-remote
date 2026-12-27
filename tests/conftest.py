"""Keep test sessions away from the real laptop's persistent credentials."""

import pytest

from laptop_remote.core import auth


@pytest.fixture(autouse=True)
def isolated_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, '_get_sessions_file_path', lambda: str(tmp_path / 'sessions.json'))
    monkeypatch.setattr(auth, 'VALID_TOKENS', set())
    monkeypatch.setattr(auth, 'PAIRED_SESSIONS', {})
    monkeypatch.setattr(auth, '_control_limits', {})
    auth.reset_rate_limits()
    yield
    auth.reset_rate_limits()
