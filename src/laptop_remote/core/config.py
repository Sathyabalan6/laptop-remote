import contextlib
import importlib.resources as _resources
import json
import os
import sys
import tempfile
import threading

_presets_lock = threading.RLock()

def get_executable_dir():
    """Return the directory that holds user-editable data (presets.json).

    For a frozen (PyInstaller) build this is next to the executable; for a
    source checkout this is the repository root (where pyproject.toml lives).
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    # core/config.py -> .../src/laptop_remote/core/config.py
    # Walk up until we find the project root (which contains pyproject.toml).
    current = os.path.dirname(os.path.abspath(__file__))
    for _ in range(5):
        if os.path.exists(os.path.join(current, 'pyproject.toml')) or \
           os.path.exists(os.path.join(current, 'presets.json')):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    # Fallback: repo root is three levels up from core/ (src/laptop_remote/core).
    return os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))

def get_user_data_dir():
    """Return user-writable config directory (e.g. ~/.config/laptop-remote or %APPDATA%/laptop-remote)."""
    if sys.platform.startswith('win'):
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    elif sys.platform.startswith('darwin'):
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/Library/Application Support')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    d = os.path.join(base, 'laptop-remote')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception as e:
        print(f"⚠️ Error creating user data directory: {e}")
    return d

def _bundled_presets_path():
    """Return the read-only defaults file shipped inside the installed package."""
    try:
        return _resources.files('laptop_remote').joinpath('presets.json')
    except Exception:
        return None


# User-writable location for customizations. Bundled defaults live inside the
# package and are merged beneath this file.
PRESETS_PATH = os.path.join(get_user_data_dir(), 'presets.json')

DEFAULT_PRESETS = {
  "youtube_hotstar": {
    "play_pause": "space",
    "skip_forward": "l",
    "skip_back": "j",
    "skip_forward_30": ["l", "l", "l"],
    "next": ["shift", "n"],
    "prev": ["shift", "p"],
    "fullscreen": "f",
    "subtitles": "c",
    "subtitles_size_up": "+",
    "subtitles_size_down": "-",
    "theater_mode": "t",
    "miniplayer": "i",
    "speed_up": ["shift", "."],
    "speed_down": ["shift", ","],
    "search_focus": "/",
    "search_url": ["ctrl", "l"],
    "skip_intro": "s",
    "browser_tab_next": ["ctrl", "tab"],
    "browser_tab_prev": ["ctrl", "shift", "tab"],
    "browser_reload": "f5",
    "back": ["alt", "left"]
  },
  "universal": {
    "play_pause": "space",
    "skip_forward": "right",
    "skip_back": "left",
    "skip_forward_30": ["right", "right", "right"],
    "next": "right",
    "prev": "left",
    "fullscreen": "f",
    "subtitles": "c",
    "subtitles_sync_advance": "z",
    "subtitles_sync_delay": ["shift", "z"],
    "audio_track_cycle": "a",
    "audio_sync_advance": ["ctrl", "-"],
    "audio_sync_delay": ["ctrl", "+"],
    "theater_mode": "t",
    "miniplayer": "i",
    "speed_up": ["shift", "."],
    "speed_down": ["shift", ","],
    "search_focus": "/",
    "search_url": ["ctrl", "l"],
    "skip_intro": "s",
    "browser_tab_next": ["ctrl", "tab"],
    "browser_tab_prev": ["ctrl", "shift", "tab"],
    "browser_reload": "f5",
    "back": ["alt", "left"]
  },
  "vlc": {
    "play_pause": "space",
    "skip_forward": "right",
    "skip_back": "left",
    "skip_forward_30": ["right", "right", "right"],
    "next": ["ctrl", "right"],
    "prev": ["ctrl", "left"],
    "fullscreen": "f",
    "subtitles": "v",
    "subtitles_sync_advance": "g",
    "subtitles_sync_delay": "h",
    "audio_track_cycle": "b",
    "audio_sync_advance": "j",
    "audio_sync_delay": "k",
    "theater_mode": "f",
    "miniplayer": "i",
    "speed_up": "]",
    "speed_down": "[",
    "search_focus": "/",
    "search_url": ["ctrl", "l"],
    "skip_intro": "s",
    "browser_tab_next": ["ctrl", "tab"],
    "browser_tab_prev": ["ctrl", "shift", "tab"],
    "browser_reload": "f5",
    "back": ["alt", "left"]
  }
}

def _valid_presets(data):
    if not isinstance(data, dict) or len(data) > 64:
        return False
    for profile, actions in data.items():
        if not isinstance(profile, str) or not 1 <= len(profile) <= 64 or not isinstance(actions, dict) or len(actions) > 128:
            return False
        for action, spec in actions.items():
            if not isinstance(action, str) or not 1 <= len(action) <= 64:
                return False
            keys = spec if isinstance(spec, list) else [spec]
            if not 1 <= len(keys) <= 8 or not all(isinstance(key, str) and 1 <= len(key) <= 64 for key in keys):
                return False
    return True


def _write_presets(data):
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(PRESETS_PATH)))
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        os.replace(temp_path, PRESETS_PATH)
        return True
    except OSError as e:
        print(f"Could not save presets: {e}")
        return False
    finally:
        if temp_path:
            with contextlib.suppress(OSError):
                os.unlink(temp_path)


def _load_default_presets():
    """Return bundled package presets.json, falling back to DEFAULT_PRESETS."""
    defaults = {k: dict(v) for k, v in DEFAULT_PRESETS.items()}
    bundled_path = _bundled_presets_path()
    if bundled_path is not None and bundled_path.is_file():
        try:
            bundled = json.loads(bundled_path.read_text(encoding='utf-8'))
            if _valid_presets(bundled):
                for k, v in bundled.items():
                    defaults[k] = v
        except (OSError, ValueError) as e:
            print(f"Could not read bundled presets: {e}")
    return defaults


def load_presets():
    with _presets_lock:
        defaults = _load_default_presets()
        if not os.path.exists(PRESETS_PATH):
            _write_presets(defaults)
            return defaults
        try:
            with open(PRESETS_PATH, encoding='utf-8') as f:
                user = json.load(f)
            if not _valid_presets(user):
                return defaults
            data = dict(defaults)
            data.update(user)
            updated = any(k not in user for k in defaults)
            if updated:
                _write_presets(data)
            return data
        except (OSError, ValueError) as e:
            print(f"Could not read presets: {e}")
            return defaults


def save_presets(new_presets):
    """Validate and atomically save user-customized preset mappings."""
    if not _valid_presets(new_presets):
        return False
    with _presets_lock:
        return _write_presets(new_presets)
