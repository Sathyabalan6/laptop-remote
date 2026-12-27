import contextlib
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
        base = os.path.expanduser('~/Library/Application Support')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    d = os.path.join(base, 'laptop-remote')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception as e:
        print(f"⚠️ Error creating user data directory: {e}")
    return d

def _resolve_presets_path():
    try:
        exec_dir = get_executable_dir()
        local_presets = os.path.join(exec_dir, 'presets.json')
        if os.path.exists(local_presets):
            return local_presets
        if os.path.exists(os.path.join(exec_dir, 'pyproject.toml')) and os.access(exec_dir, os.W_OK):
            return local_presets
    except Exception as e:
        print(f"⚠️ Error resolving local presets: {e}")
    return os.path.join(get_user_data_dir(), 'presets.json')

PRESETS_PATH = _resolve_presets_path()

DEFAULT_PRESETS = {
  "youtube_hotstar": {
    "play_pause": "space",
    "skip_forward": "l",
    "skip_back": "j",
    "skip_forward_30": ["l", "l", "l"],
    "next": ["shift", "n"],
    "fullscreen": "f",
    "subtitles": "c",
    "back": ["alt", "left"],
    "search_focus": "/",
    "search_url": ["ctrl", "l"],
    "skip_intro": "s",
    "speed_up": ["shift", ">"],
    "speed_down": ["shift", "<"],
    "theater_mode": "t",
    "miniplayer": "i",
    "subtitles_size_up": "+",
    "subtitles_size_down": "-",
    "audio_track_cycle": "b"
  },
  "universal": {
    "play_pause": "space",
    "skip_forward": "right",
    "skip_back": "left",
    "skip_forward_30": ["right", "right", "right"],
    "next": "right",
    "fullscreen": "f",
    "subtitles": "c",
    "back": ["alt", "left"],
    "search_focus": "/",
    "search_url": ["ctrl", "l"],
    "skip_intro": "s",
    "speed_up": ["shift", ">"],
    "speed_down": ["shift", "<"],
    "theater_mode": "t",
    "miniplayer": "i",
    "subtitles_size_up": "+",
    "subtitles_size_down": "-",
    "audio_track_cycle": "b"
  },
  "vlc": {
    "play_pause": "space",
    "skip_forward": "right",
    "skip_back": "left",
    "skip_forward_30": ["right", "right", "right"],
    "next": ["ctrl", "right"],
    "fullscreen": "f",
    "subtitles": "v",
    "back": ["alt", "left"],
    "search_focus": "/",
    "search_url": ["ctrl", "l"],
    "speed_up": "]",
    "speed_down": "[",
    "subtitles_sync_advance": "h",
    "subtitles_sync_delay": "g",
    "audio_track_cycle": "b",
    "audio_sync_advance": "k",
    "audio_sync_delay": "j"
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


def load_presets():
    with _presets_lock:
        if not os.path.exists(PRESETS_PATH):
            _write_presets(DEFAULT_PRESETS)
            return DEFAULT_PRESETS
        try:
            with open(PRESETS_PATH, encoding='utf-8') as f:
                data = json.load(f)
            if not _valid_presets(data):
                return DEFAULT_PRESETS
            updated = False
            for k, v in DEFAULT_PRESETS.items():
                if k not in data:
                    data[k] = v
                    updated = True
            if updated:
                _write_presets(data)
            return data
        except (OSError, ValueError) as e:
            print(f"Could not read presets: {e}")
            return DEFAULT_PRESETS


def save_presets(new_presets):
    """Validate and atomically save user-customized preset mappings."""
    if not _valid_presets(new_presets):
        return False
    with _presets_lock:
        return _write_presets(new_presets)
