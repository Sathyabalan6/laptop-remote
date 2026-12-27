import contextlib
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from .config import load_presets
from .auth import control_owner
from .keys import char_to_press, key_name_to_code, split_keys
from .logger import logger  # type: ignore

_pyautogui_module = None
_pyautogui_attempted = False


def _get_pyautogui():
    global _pyautogui_module, _pyautogui_attempted
    if not _pyautogui_attempted:
        _pyautogui_attempted = True
        try:
            import pyautogui
            pyautogui.PAUSE = 0
            pyautogui.FAILSAFE = False
            pyautogui.MINIMUM_DURATION = 0
            pyautogui.MINIMUM_SLEEP = 0
            _pyautogui_module = pyautogui
        except (Exception, SystemExit):
            _pyautogui_module = None
    return _pyautogui_module


class _LazyPyAutoGUI:
    def __getattr__(self, name: str) -> Any:
        pg = _get_pyautogui()
        if pg is None:
            raise AttributeError(f"pyautogui is not available on this platform (cannot access {name})")
        return getattr(pg, name)

    def __bool__(self) -> bool:
        return _get_pyautogui() is not None


pyautogui: Any = _LazyPyAutoGUI()

IS_WINDOWS = sys.platform.startswith('win')
IS_MAC = sys.platform.startswith('darwin')

if IS_WINDOWS:
    with contextlib.suppress(Exception):
        import ctypes
        windll = getattr(ctypes, 'windll', None)
        if windll:
            try:
                windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                windll.user32.SetProcessDPIAware()

# ── Wayland detection ────────────────────────────────────────────────────────
# On Linux under a Wayland compositor, pyautogui's XTEST-based mouse injection
# talks to an Xwayland server and never reaches the real on-screen cursor.
# We detect this and use a Wayland-native virtual input tool instead.
IS_WAYLAND = (
    sys.platform.startswith('linux')
    and bool(os.environ.get('WAYLAND_DISPLAY'))
    and os.environ.get('XDG_SESSION_TYPE', '').lower() != 'x11'
)

# Locate a Wayland-native input CLI (ydotool / dotool).
def _find_wayland_tool():
    for name in ('ydotool', 'dotool'):
        path = shutil.which(name)
        if path:
            return name, path
    return None, None

WAYLAND_TOOL, WAYLAND_TOOL_PATH = _find_wayland_tool()


def _ydotool_socket_paths():
    """Return candidate socket paths, in ydotool's own lookup order.

    ydotool/ydotoold resolve the socket as:
        1. $YDOTOOL_SOCKET (if set)
        2. $XDG_RUNTIME_DIR/.ydotool_socket
        3. /tmp/.ydotool_socket
    """
    paths = []
    env_sock = os.environ.get('YDOTOOL_SOCKET')
    if env_sock:
        paths.append(env_sock)
    xdg = os.environ.get('XDG_RUNTIME_DIR')
    if xdg:
        paths.append(os.path.join(xdg, '.ydotool_socket'))
    paths.append('/tmp/.ydotool_socket')  # noqa: S108
    return paths


def _ydotoold_socket():
    """Return the first reachable ydotool socket path, or None.

    ydotool's daemon listens on a **datagram** (SOCK_DGRAM) Unix socket, so we
    must probe with SOCK_DGRAM — connecting with SOCK_STREAM raises
    "Protocol wrong type for socket" (errno 91).
    """
    import socket as _socket
    for path in _ydotool_socket_paths():
        if not os.path.exists(path):
            continue
        for sock_type in (_socket.SOCK_DGRAM, _socket.SOCK_STREAM):
            with contextlib.suppress(Exception):
                with _socket.socket(_socket.AF_UNIX, sock_type) as s:
                    s.settimeout(0.1)
                    s.connect(path)
                    return path
    return None


def _ydotoold_running():
    """Check whether the ydotool daemon is reachable (any known socket)."""
    return _ydotoold_socket() is not None


def _ensure_wayland_daemon():
    """Try to start the ydotool daemon if the binary exists but isn't running.

    When the user is a member of the `input` group, ydotoold can run without
    root privileges. Returns True if a daemon is (now) available.
    """
    if WAYLAND_TOOL != 'ydotool':
        return False
    if _ydotoold_running():
        return True
    # Prefer the systemd user service if it exists (Ubuntu/Debian package sets
    # one up with Restart=always). Fall back to spawning the daemon directly.
    with contextlib.suppress(Exception):
        probe = subprocess.run(
            ['systemctl', '--user', 'start', 'ydotool.service'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5.0,
        )
        if probe.returncode == 0:
            for _ in range(10):
                time.sleep(0.1)
                if _ydotoold_running():
                    return True
    daemon = shutil.which('ydotoold')
    if not daemon:
        return False
    with contextlib.suppress(Exception):
        subprocess.Popen(
            [daemon],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        # Give it a moment to create its socket.
        for _ in range(10):
            time.sleep(0.1)
            if _ydotoold_running():
                return True
    return False

USE_NATIVE_MOUSE = False
HAS_WIN32GUI = False

win32api: Any = None
win32con: Any = None
win32gui: Any = None

if IS_WINDOWS:
    try:
        import win32api  # type: ignore # noqa: F401
        import win32con  # type: ignore # noqa: F401
        try:
            import win32gui  # type: ignore # noqa: F401
            HAS_WIN32GUI = True
        except ImportError:
            pass
        def _move_mouse(x, y):
            win32api.SetCursorPos((int(x), int(y)))
        def _click_mouse(button='left'):
            if button == 'left':
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
                time.sleep(0.04)
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            else:
                win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTDOWN, 0, 0)
                time.sleep(0.04)
                win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTUP, 0, 0)
        def _mouse_down(button='left'):
            if button == 'left':
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
            else:
                win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTDOWN, 0, 0)
        def _mouse_up(button='left'):
            if button == 'left':
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            else:
                win32api.mouse_event(win32con.MOUSEEVENTF_RIGHTUP, 0, 0)
        def _scroll_mouse(clicks):
            if win32api and win32con:
                win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, int(clicks * 120), 0)
            elif pyautogui:
                pyautogui.scroll(clicks)
        USE_NATIVE_MOUSE = True
    except ImportError:
        pass

elif IS_MAC:
    try:
        from Quartz.CoreGraphics import (  # type: ignore # noqa: F401
            CGEventCreateMouseEvent,
            CGEventPost,
            kCGEventLeftMouseDown,
            kCGEventLeftMouseUp,
            kCGEventMouseMoved,
            kCGEventRightMouseDown,
            kCGEventRightMouseUp,
            kCGHIDEventTap,
            kCGMouseButtonLeft,
            kCGMouseButtonRight,
        )
        def _move_mouse(x, y):
            event = CGEventCreateMouseEvent(None, kCGEventMouseMoved, (x, y), kCGMouseButtonLeft)
            CGEventPost(kCGHIDEventTap, event)
        def _click_mouse(button='left'):
            x, y = pyautogui.position() if pyautogui else (SCREEN_W // 2, SCREEN_H // 2)
            if button == 'left':
                down = CGEventCreateMouseEvent(None, kCGEventLeftMouseDown, (x, y), kCGMouseButtonLeft)
                up = CGEventCreateMouseEvent(None, kCGEventLeftMouseUp, (x, y), kCGMouseButtonLeft)
            else:
                down = CGEventCreateMouseEvent(None, kCGEventRightMouseDown, (x, y), kCGMouseButtonRight)
                up = CGEventCreateMouseEvent(None, kCGEventRightMouseUp, (x, y), kCGMouseButtonRight)
            CGEventPost(kCGHIDEventTap, down)
            time.sleep(0.04)
            CGEventPost(kCGHIDEventTap, up)
        def _mouse_down(button='left'):
            x, y = pyautogui.position() if pyautogui else (SCREEN_W // 2, SCREEN_H // 2)
            ev_type = kCGEventLeftMouseDown if button == 'left' else kCGEventRightMouseDown
            btn = kCGMouseButtonLeft if button == 'left' else kCGMouseButtonRight
            ev = CGEventCreateMouseEvent(None, ev_type, (x, y), btn)
            CGEventPost(kCGHIDEventTap, ev)
        def _mouse_up(button='left'):
            x, y = pyautogui.position() if pyautogui else (SCREEN_W // 2, SCREEN_H // 2)
            ev_type = kCGEventLeftMouseUp if button == 'left' else kCGEventRightMouseUp
            btn = kCGMouseButtonLeft if button == 'left' else kCGMouseButtonRight
            ev = CGEventCreateMouseEvent(None, ev_type, (x, y), btn)
            CGEventPost(kCGHIDEventTap, ev)
        def _scroll_mouse(clicks):
            if pyautogui:
                pyautogui.scroll(clicks)
        USE_NATIVE_MOUSE = True
    except ImportError:
        pass

def _run_wayland_tool(args, timeout=1.0):
    """Run the detected Wayland input tool. Returns True on success.

    For ydotool, we pass the resolved socket path via YDOTOOL_SOCKET so the CLI
    talks to the daemon regardless of where it created its socket
    ($XDG_RUNTIME_DIR vs /tmp).
    """
    if not WAYLAND_TOOL_PATH:
        return False
    env = os.environ.copy()
    if WAYLAND_TOOL == 'ydotool':
        sock = _ydotoold_socket()
        if sock:
            env['YDOTOOL_SOCKET'] = sock
    try:
        result = subprocess.run(
            [WAYLAND_TOOL_PATH] + args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=env,
        )
        return result.returncode == 0
    except Exception:
        return False


def _run_wayland_tool_stdin(commands, timeout=2.0):
    """Run the Wayland tool with newline-separated commands on stdin (dotool).

    dotool reads a command stream from stdin, so a whole key sequence can be
    delivered in one process — avoiding the daemon releasing keys between calls.
    """
    if not WAYLAND_TOOL_PATH:
        return False
    env = os.environ.copy()
    if WAYLAND_TOOL == 'ydotool':
        sock = _ydotoold_socket()
        if sock:
            env['YDOTOOL_SOCKET'] = sock
    try:
        result = subprocess.run(
            [WAYLAND_TOOL_PATH],
            input=("\n".join(commands) + "\n").encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=env,
        )
        return result.returncode == 0
    except Exception:
        return False


def _wayland_key_sequence(events):
    """Send a sequence of (keycode, is_down) events in one tool invocation.

    This is important for ydotool: ydotoold releases any keys still held when
    the client disconnects, so sending keydown and keyup as two separate
    processes cancels them out. Combining them into a single call works.
    """
    events = list(events)
    if not events or not WAYLAND_TOOL_PATH:
        return False
    if WAYLAND_TOOL == 'dotool':
        commands = [f"{'keydown' if down else 'keyup'} {code}" for code, down in events]
        return _run_wayland_tool_stdin(commands)
    # ydotool: 'key 42:1 15:1 15:0 42:0'
    args = ['key'] + [f"{code}:{1 if down else 0}" for code, down in events]
    return _run_wayland_tool(args)


def _wayland_tap_keycode(code):
    """Press and release a key by Linux keycode (single invocation)."""
    return _wayland_key_sequence([(code, True), (code, False)])


def _wayland_press_name(name):
    """Tap a named key (e.g. 'enter', 'f5') via the Wayland tool."""
    code = key_name_to_code(name)
    if code is not None:
        return _wayland_tap_keycode(code)
    return False


def _wayland_type_text(text):
    """Type raw text via the Wayland tool.

    Prefers ydotool's native 'type' subcommand (handles arbitrary UTF-8);
    falls back to per-character keycode injection for dotool.
    """
    if not text:
        return True
    if WAYLAND_TOOL == 'ydotool':
        return _run_wayland_tool(['type', '--', text], timeout=5.0)
    # dotool has no higher-level 'type'; inject char by char in one stream.
    events = []
    for ch in text:
        m = char_to_press(ch)
        if m is None:
            return False
        code, needs_shift = m
        if needs_shift:
            events.append((key_name_to_code('shift'), True))
        events.append((code, True))
        events.append((code, False))
        if needs_shift:
            events.append((key_name_to_code('shift'), False))
    return _wayland_key_sequence(events)


def _wayland_hotkey(modifiers, key):
    """Press a modifier+key combo in a single tool invocation."""
    mod_codes = [key_name_to_code(m) for m in modifiers]
    mod_codes = [c for c in mod_codes if c is not None]
    key_code = key_name_to_code(key)
    if key_code is None:
        shifted = char_to_press(key)
        if shifted is None:
            return False
        key_code, needs_shift = shifted
        if needs_shift and key_name_to_code('shift') not in mod_codes:
            mod_codes.append(key_name_to_code('shift'))

    events = [(c, True) for c in mod_codes]
    events.append((key_code, True))
    events.append((key_code, False))
    events.extend((c, False) for c in reversed(mod_codes))
    return _wayland_key_sequence(events)


def _wayland_send_keys(keys):
    """Route a key spec (single name or list) through the Wayland tool."""
    items = split_keys(keys)
    if not items:
        return

    # Repeated single key (e.g. ['right','right','right'] => 3 presses).
    if len(items) == 1:
        name = items[0][0]
        if key_name_to_code(name) is not None:
            return _wayland_press_name(name)
        # Single unknown key: try to type it as a raw character.
        return _wayland_type_text(name)

    if all(x == items[0] for x in items):
        # Same key repeated (e.g. ['l','l','l']).
        code = key_name_to_code(items[0][0])
        if code is not None:
            for _ in items:
                if not _wayland_tap_keycode(code):
                    return False
                time.sleep(0.05)
            return True

    # Modifier + key hotkey (e.g. ['ctrl','l']).
    mods = [k for k, is_mod in items if is_mod]
    non_mods = [k for k, is_mod in items if not is_mod]
    if mods and len(non_mods) == 1:
        return _wayland_hotkey(mods, non_mods[0])

    # Fallback: press each key sequentially.
    for name, _ in items:
        if key_name_to_code(name) is not None:
            if not _wayland_press_name(name):
                return False
        else:
            if not _wayland_type_text(name):
                return False
    return True

if not USE_NATIVE_MOUSE:
    # Linux (X11 or Wayland): pick the backend at CALL time, not import time.
    # This follows the real session and keeps the functions testable, since
    # IS_WAYLAND / WAYLAND_TOOL_PATH can be monkeypatched.
    def _move_mouse(x, y):
        if IS_WAYLAND and WAYLAND_TOOL_PATH:
            if WAYLAND_TOOL == 'dotool':
                ok = _run_wayland_tool(['mouseto', str(int(x)), str(int(y))])
            else:  # ydotool
                ok = _run_wayland_tool(['mousemove', '--absolute', str(int(x)), str(int(y))])
            return ok
        if IS_WAYLAND:
            return False
        if pyautogui:
            # Fallback (Xorg session or Xwayland-only apps)
            pyautogui.moveTo(x, y, duration=0)
        else:
            return False

    def _click_mouse(button='left'):
        btn = {'left': 'left', 'right': 'right', 'middle': 'middle'}.get(button, 'left')
        if IS_WAYLAND and WAYLAND_TOOL_PATH:
            if WAYLAND_TOOL == 'dotool':
                ok = _run_wayland_tool(['click', btn])
            else:  # ydotool
                # ydotool button encoding is a bitmask: low nibble selects the
                # button (0x00 left, 0x01 right, 0x02 middle) and 0xC0 = full
                # click (0x40 down + 0x80 up). 0x40 alone leaves it held down.
                ok = _run_wayland_tool(['click', {'left': '0xC0', 'right': '0xC1', 'middle': '0xC2'}.get(btn, '0xC0')])
            return ok
        if IS_WAYLAND:
            return False
        if pyautogui:
            pyautogui.click(button=button)
        else:
            return False

    def _mouse_down(button='left'):
        btn = {'left': 'left', 'right': 'right', 'middle': 'middle'}.get(button, 'left')
        if IS_WAYLAND and WAYLAND_TOOL_PATH:
            if WAYLAND_TOOL == 'dotool':
                ok = _run_wayland_tool(['keydown', btn])
            else:  # ydotool 0x40 = down
                ok = _run_wayland_tool(['click', {'left': '0x40', 'right': '0x41', 'middle': '0x42'}.get(btn, '0x40')])
            return ok
        if IS_WAYLAND:
            return False
        if pyautogui:
            pyautogui.mouseDown(button=button)
        else:
            return False

    def _mouse_up(button='left'):
        btn = {'left': 'left', 'right': 'right', 'middle': 'middle'}.get(button, 'left')
        if IS_WAYLAND and WAYLAND_TOOL_PATH:
            if WAYLAND_TOOL == 'dotool':
                ok = _run_wayland_tool(['keyup', btn])
            else:  # ydotool 0x80 = up
                ok = _run_wayland_tool(['click', {'left': '0x80', 'right': '0x81', 'middle': '0x82'}.get(btn, '0x80')])
            return ok
        if IS_WAYLAND:
            return False
        if pyautogui:
            pyautogui.mouseUp(button=btn)
        else:
            return False

    def _scroll_mouse(clicks):
        if IS_WAYLAND and WAYLAND_TOOL_PATH:
            if WAYLAND_TOOL == 'dotool':
                ok = _run_wayland_tool(['scroll', str(clicks)])
            else:
                # ydotool uses `mousemove -w -- 0 <vertical>` for mouse wheel scrolling.
                # In ydotool, negative vertical is wheel up, positive is wheel down.
                ok = _run_wayland_tool(['mousemove', '-w', '--', '0', str(-clicks)])
            return ok
        if IS_WAYLAND:
            return False
        if pyautogui:
            pyautogui.scroll(clicks)
        else:
            return False

def _zoom_mouse(clicks):
    if IS_WAYLAND and WAYLAND_TOOL_PATH:
        repeat = max(1, min(4, abs(clicks)))
        key_target = 'equal' if clicks > 0 else 'minus'
        return all(_wayland_hotkey(['ctrl'], key_target) for _ in range(repeat))
    if IS_WAYLAND:
        return False
    mod_key = 'command' if sys.platform.startswith('darwin') else 'ctrl'
    if pyautogui:
        try:
            pyautogui.keyDown(mod_key)
            pyautogui.scroll(clicks)
        finally:
            pyautogui.keyUp(mod_key)
        return True
    return False

class InputBackend:
    @staticmethod
    def move_mouse(x, y):
        return _move_mouse(x, y)

    @staticmethod
    def click_mouse(button='left'):
        return _click_mouse(button)

    @staticmethod
    def mouse_down(button='left'):
        return _mouse_down(button)

    @staticmethod
    def mouse_up(button='left'):
        return _mouse_up(button)

    @staticmethod
    def scroll_mouse(clicks):
        return _scroll_mouse(clicks)

    @staticmethod
    def zoom_mouse(clicks):
        return _zoom_mouse(clicks)

    @staticmethod
    def send_keys(keys):
        """Send a key, a hotkey combo, or repeat a key.

        Accepts either a single key name string, or a list of key names.
        A list where every element is the same key is treated as repeated
        presses; otherwise it is treated as a modifier+key hotkey.
        """
        if IS_WAYLAND:
            return _wayland_send_keys(keys) if WAYLAND_TOOL_PATH else False
        if not pyautogui:
            return False
        try:
            if isinstance(keys, list):
                if len(keys) > 0 and all(x == keys[0] for x in keys):
                    for k in keys:
                        pyautogui.press(k)
                        time.sleep(0.05)
                else:
                    pyautogui.hotkey(*keys)
            else:
                pyautogui.press(keys)
        except Exception:
            logger.warning("Failed to simulate keyboard input")
            return False

def _detect_screen_size():
    if IS_WINDOWS and USE_NATIVE_MOUSE and win32api:
        with contextlib.suppress(Exception):
            return win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
    if not IS_WAYLAND:
        with contextlib.suppress(Exception):
            if pyautogui:
                return pyautogui.size()
    return 1920, 1080


SCREEN_W, SCREEN_H = _detect_screen_size()

# ── Startup diagnostics ───────────────────────────────────────────────────────
if IS_WAYLAND:
    if WAYLAND_TOOL_PATH:
        if WAYLAND_TOOL == 'ydotool' and not _ydotoold_running() and not _ensure_wayland_daemon():
            logger.warning("⚠️  ydotool found, but its daemon (ydotoold) is not running.")
            logger.warning("   Mouse control will NOT work until it is started.")
            logger.warning("   Run once:  sudo usermod -aG input $USER   (then log out/in)")
            logger.warning("   Then:       ydotoold &")
    else:
        logger.warning("⚠️  Wayland detected, but no native input tool found.")
        logger.warning("   Mouse move/click/scroll AND keyboard/text input will NOT work.")
        logger.warning("   Install ydotool: sudo apt install ydotool")

INPUT_LOCK = threading.Lock()
_last_cursor_pos = (SCREEN_W // 2, SCREEN_H // 2)

def get_cursor_position():
    global _last_cursor_pos
    if IS_WINDOWS and USE_NATIVE_MOUSE and win32api:
        try:
            _last_cursor_pos = win32api.GetCursorPos()
            return _last_cursor_pos
        except Exception:
            with contextlib.suppress(Exception):
                if pyautogui:
                    _last_cursor_pos = pyautogui.position()
            return _last_cursor_pos
    elif IS_WAYLAND:
        # Under Wayland, pyautogui.position() reads from Xwayland and returns a
        # stale value; the real compositor cursor position is not queryable via
        # Xlib. Track the cursor in software from our own absolute moves instead.
        return _last_cursor_pos
    else:
        with contextlib.suppress(Exception):
            if pyautogui:
                _last_cursor_pos = pyautogui.position()
        return _last_cursor_pos

RESOLUTION_SCALE = max(1.0, SCREEN_W / 1920.0)
BASE_SPEED   = 3.2 * RESOLUTION_SCALE
ACCEL_POWER  = 1.35

def apply_acceleration(delta, base_speed=BASE_SPEED, accel_power=ACCEL_POWER):
    sign = 1 if delta >= 0 else -1
    ad = abs(delta)
    if ad < 1.0:
        return delta * base_speed * 0.8
    if ad < 3.0:
        return delta * base_speed
    return sign * (ad ** accel_power) * base_speed

def is_wayland_missing_daemon():
    """Return True if running on Wayland and no input daemon or tool is active."""
    if not IS_WAYLAND:
        return False
    if not WAYLAND_TOOL_PATH:
        return True
    return WAYLAND_TOOL == 'ydotool' and not _ydotoold_running()

_screen_bounds_cache = None
_screen_bounds_time = 0.0

def get_screen_bounds():
    global _screen_bounds_cache, _screen_bounds_time
    now = time.time()
    if _screen_bounds_cache is not None and (now - _screen_bounds_time) < 15.0:
        return _screen_bounds_cache

    bounds = None
    if IS_WINDOWS and USE_NATIVE_MOUSE and win32api and win32con:
        with contextlib.suppress(Exception):
            min_x = win32api.GetSystemMetrics(win32con.SM_XVIRTUALSCREEN)
            min_y = win32api.GetSystemMetrics(win32con.SM_YVIRTUALSCREEN)
            max_x = min_x + win32api.GetSystemMetrics(win32con.SM_CXVIRTUALSCREEN) - 1
            max_y = min_y + win32api.GetSystemMetrics(win32con.SM_CYVIRTUALSCREEN) - 1
            bounds = (min_x, min_y, max_x, max_y)
    elif sys.platform.startswith('darwin'):
        with contextlib.suppress(Exception):
            import AppKit  # type: ignore
            screens = AppKit.NSScreen.screens()
            if screens:
                min_x = int(min(s.frame().origin.x for s in screens))
                min_y = int(min(s.frame().origin.y for s in screens))
                max_x = int(max(s.frame().origin.x + s.frame().size.width for s in screens)) - 1
                max_y = int(max(s.frame().origin.y + s.frame().size.height for s in screens)) - 1
                bounds = (min_x, min_y, max_x, max_y)
    elif sys.platform.startswith('linux') and not IS_WAYLAND:
        with contextlib.suppress(Exception):
            from Xlib import display
            d = display.Display()
            s = d.screen()
            w, h = s.width_in_pixels, s.height_in_pixels
            d.close()
            bounds = (0, 0, w - 1, h - 1)

    if bounds is None:
        bounds = (0, 0, SCREEN_W - 1, SCREEN_H - 1)

    _screen_bounds_cache = bounds
    _screen_bounds_time = now
    return bounds

def finite_number(value, limit=100000.0):
    if isinstance(value, bool):
        raise ValueError("Expected a number")
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("Expected a finite number")
    return max(-limit, min(limit, n))


def handle_mouse_move(dx, dy, sens=1.0):
    global _last_cursor_pos
    with INPUT_LOCK:
        try:
            dx, dy = finite_number(dx), finite_number(dy)
        except (ValueError, TypeError, OverflowError):
            return {'ok': False, 'error': 'Invalid mouse movement'}
        try:
            sens = max(0.1, min(5.0, finite_number(sens)))
        except (ValueError, TypeError, OverflowError):
            sens = 1.0

        base_speed = BASE_SPEED * sens
        accel_power = max(1.0, min(1.8, ACCEL_POWER + 0.1 * (sens - 1.0)))

        adx = apply_acceleration(dx, base_speed, accel_power)
        ady = apply_acceleration(dy, base_speed, accel_power)

        x, y = get_cursor_position()
        min_x, min_y, max_x, max_y = get_screen_bounds()
        nx = max(min_x, min(max_x, int(round(x + adx))))
        ny = max(min_y, min(max_y, int(round(y + ady))))
        if InputBackend.move_mouse(nx, ny) is False:
            return {'ok': False, 'error': 'Mouse backend unavailable'}
        _last_cursor_pos = (nx, ny)


_held_buttons = {}


def release_remote_buttons(owner=None):
    """Release only held buttons belonging to this device (or all on shutdown)."""
    with INPUT_LOCK:
        for button, held_owner in list(_held_buttons.items()):
            if owner is None or owner == held_owner:
                try:
                    InputBackend.mouse_up(button)
                except Exception:
                    logger.warning("Could not release remote mouse button")
                finally:
                    _held_buttons.pop(button, None)


def handle_mouse_click(button='left', action='click'):
    if button not in ('left', 'right') or action not in ('click', 'down', 'up'):
        return {'ok': False, 'error': 'Invalid mouse button or action'}
    owner = control_owner.get()
    with INPUT_LOCK:
        if button in _held_buttons and _held_buttons[button] != owner:
            return {'ok': False, 'error': 'Mouse button held by another device'}
        if action == 'down':
            if button not in _held_buttons:
                if InputBackend.mouse_down(button) is False:
                    return {'ok': False, 'error': 'Mouse backend unavailable'}
                _held_buttons[button] = owner
        elif action == 'up':
            if button in _held_buttons:
                InputBackend.mouse_up(button)
                _held_buttons.pop(button, None)
        else:
            if InputBackend.click_mouse(button) is False:
                return {'ok': False, 'error': 'Mouse backend unavailable'}
        return {'ok': True}


_scroll_accumulator = 0.0
_zoom_accumulator = 0.0


def reset_scroll_accumulator():
    global _scroll_accumulator
    with INPUT_LOCK:
        _scroll_accumulator = 0.0


def reset_zoom_accumulator():
    global _zoom_accumulator
    with INPUT_LOCK:
        _zoom_accumulator = 0.0


def handle_mouse_stop():
    global _scroll_accumulator
    with INPUT_LOCK:
        if abs(_scroll_accumulator) >= 0.5:
            final_click = 1 if _scroll_accumulator > 0 else -1
            _scroll_accumulator = 0.0
            InputBackend.scroll_mouse(final_click)
        else:
            _scroll_accumulator = 0.0
    reset_zoom_accumulator()


def handle_mouse_zoom(delta):
    global _zoom_accumulator
    with INPUT_LOCK:
        try:
            delta = finite_number(delta)
        except (ValueError, TypeError, OverflowError):
            return {'ok': False, 'error': 'Invalid zoom delta'}
        if delta == 0.0:
            return
        _zoom_accumulator += delta
        try:
            clicks = int(_zoom_accumulator)
        except (ValueError, TypeError, OverflowError):
            clicks = 0
        if clicks != 0:
            _zoom_accumulator -= clicks
            clicks = max(-5, min(5, clicks))
            InputBackend.zoom_mouse(clicks)


def handle_mouse_scroll(dy):
    global _scroll_accumulator
    with INPUT_LOCK:
        try:
            dy = finite_number(dy)
        except (ValueError, TypeError, OverflowError):
            return {'ok': False, 'error': 'Invalid scroll delta'}
        if dy == 0.0:
            return
        _scroll_accumulator += dy
        clicks = int(_scroll_accumulator)
        if clicks != 0:
            _scroll_accumulator -= clicks
            clicks = max(-15, min(15, clicks))
            if InputBackend.scroll_mouse(clicks) is False:
                return {'ok': False, 'error': 'Mouse backend unavailable'}

def presentation_start_key():
    if IS_WINDOWS and HAS_WIN32GUI and win32gui:
        with contextlib.suppress(Exception):
            title = win32gui.GetWindowText(win32gui.GetForegroundWindow()).lower()
            if any(k in title for k in ('slides', 'canva', 'prezi', 'docs.google')):
                return ['ctrl', 'f5']
    return ['f5']

def _log_action(msg):
    """Log user-initiated input actions at DEBUG level."""
    logger.debug(f"[input] {msg}")


def handle_text_input(text, press_enter=False):
    if not isinstance(text, str) or len(text) > 8192 or not isinstance(press_enter, bool):
        return {'ok': False, 'error': 'Invalid text (maximum 8192 characters)'}
    _log_action(f"text input length={len(text)} enter={press_enter}")
    with INPUT_LOCK:
        if (IS_WAYLAND and not WAYLAND_TOOL_PATH) or (not IS_WAYLAND and not pyautogui):
            return {'ok': False, 'error': 'Keyboard input backend unavailable'}
        if not text:
            if press_enter:
                if IS_WAYLAND and WAYLAND_TOOL_PATH:
                    return {'ok': _wayland_press_name('enter')}
                elif pyautogui:
                    pyautogui.press('enter')
                return {'ok': True}
            return {'ok': False, 'error': 'No text provided'}
        try:
            if IS_WAYLAND and WAYLAND_TOOL_PATH:
                if not _wayland_type_text(text):
                    return {'ok': False, 'error': 'Wayland text input failed'}
                if press_enter and not _wayland_press_name('enter'):
                    return {'ok': False, 'error': 'Wayland Enter failed'}
                return {'ok': True}

            typed = False
            with contextlib.suppress(Exception):
                import pyperclip
                pyperclip.copy(text)
                if pyautogui:
                    pyautogui.hotkey('command' if IS_MAC else 'ctrl', 'v')
                    typed = True

            if not typed and pyautogui:
                pyautogui.write(text, interval=0)

            if press_enter and pyautogui:
                pyautogui.press('enter')
            return {'ok': True}
        except Exception as e:
            logger.warning('Text input failed: %s', type(e).__name__)
            return {'ok': False, 'error': 'Text input failed'}

_last_key_press_time = 0.0
_KEY_MIN_INTERVAL = 0.07  # Max ~14 keys per second
_UNTHROTTLED_KEYS = {'backspace', 'delete'}

def handle_key(action, preset='universal'):
    global _last_key_press_time
    if not isinstance(action, str) or not action or len(action) > 64 or not isinstance(preset, str) or len(preset) > 64:
        return {'ok': False, 'error': 'Invalid key action or preset'}
    now = time.monotonic()
    if action not in _UNTHROTTLED_KEYS:
        if now - _last_key_press_time < _KEY_MIN_INTERVAL:
            return {'ok': False, 'throttled': True}
        _last_key_press_time = now

    _log_action(f"key={action!r} preset={preset!r}")

    def press(key):
        """Press a single named key through the active backend."""
        if IS_WAYLAND and WAYLAND_TOOL_PATH:
            return _wayland_press_name(key)
        elif pyautogui:
            pyautogui.press(key)
            return True
        return False

    with INPUT_LOCK:
        if not action:
            return {'ok': False, 'error': 'No action provided'}

        if action in ('mute', 'vol_up', 'vol_down'):
            from .audio import get_volume, set_volume, toggle_mute
            if action == 'mute':
                return toggle_mute()
            elif action == 'vol_up':
                curr = get_volume()
                return set_volume(min(100, curr['volume'] + 5))
            elif action == 'vol_down':
                curr = get_volume()
                return set_volume(max(0, curr['volume'] - 5))
            return {'ok': True}

        presentation_actions = {
            'next_slide': lambda: press('right'),
            'prev_slide': lambda: press('left'),
            'present_start': lambda: InputBackend.send_keys(presentation_start_key()),
            'present_exit': lambda: press('esc'),
        }
        if action in presentation_actions:
            return {'ok': presentation_actions[action]() is not False}

        mod_cmd = 'command' if IS_MAC else 'ctrl'
        direct_keys = {
            'enter': 'enter',
            'backspace': 'backspace',
            'escape': 'esc',
            'esc': 'esc',
            'tab': 'tab',
            'shift_tab': ['shift', 'tab'],
            'up': 'up',
            'down': 'down',
            'left': 'left',
            'right': 'right',
            'pageup': 'pageup',
            'pagedown': 'pagedown',
            'home': 'home',
            'end': 'end',
            'space': 'space',
            'search_url': [mod_cmd, 'l'],
            'search_focus': '/',
            'browser_back': ['command', '['] if IS_MAC else ['alt', 'left'],
            'browser_forward': ['command', ']'] if IS_MAC else ['alt', 'right'],
            'browser_tab_next': ['command', 'option', 'right'] if IS_MAC else ['ctrl', 'tab'],
            'browser_tab_prev': ['command', 'option', 'left'] if IS_MAC else ['ctrl', 'shift', 'tab'],
            'next_tab': ['command', 'option', 'right'] if IS_MAC else ['ctrl', 'tab'],
            'prev_tab': ['command', 'option', 'left'] if IS_MAC else ['ctrl', 'shift', 'tab'],
            'browser_reload': ['command', 'r'] if IS_MAC else 'f5',
            'reload': ['command', 'r'] if IS_MAC else 'f5',
            'copy': [mod_cmd, 'c'],
            'paste': [mod_cmd, 'v'],
            'undo': [mod_cmd, 'z'],
            'redo': ['command', 'shift', 'z'] if IS_MAC else ['ctrl', 'y'],
            'select_all': [mod_cmd, 'a'],
            'app_switch': ['command', 'tab'] if IS_MAC else ['alt', 'tab'],
            'screenshot': ['command', 'shift', '4'] if IS_MAC else (['win', 'shift', 's'] if IS_WINDOWS else ['printscreen']),
            'close_window': ['command', 'w'] if IS_MAC else ['alt', 'f4'],
            'close_tab': [mod_cmd, 'w'],
            'lock_screen': ['ctrl', 'command', 'q'] if IS_MAC else (['win', 'l'] if IS_WINDOWS else ['ctrl', 'alt', 'l']),
        }
        if action in direct_keys:
            return {'ok': InputBackend.send_keys(direct_keys[action]) is not False}

        presets_map = load_presets()
        preset_config = presets_map.get(preset, presets_map.get('universal', {}))
        keys = preset_config.get(action)
        if keys:
            return {'ok': InputBackend.send_keys(keys) is not False}

        if len(action) == 1 or action.isalnum():
            return {'ok': press(action) is not False}

        return {'ok': False, 'error': f"Key map missing for action '{action}' in preset '{preset}'"}
