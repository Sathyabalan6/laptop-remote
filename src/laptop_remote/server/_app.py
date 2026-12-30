"""Flask application construction and shared runtime state.

This module owns the Flask ``app`` and ``socketio`` instances plus the
process-global runtime objects (laser overlay, authorized session ids) that
the REST routes, WebSocket handlers, and discovery subsystem all share.

It intentionally does NOT import ``routes`` / ``websocket`` here; those modules
import ``app``/``socketio`` from this module and register themselves, keeping
the dependency direction one-way.
"""

import os
import secrets
import sys
import threading

from flask import Flask, request
from flask_socketio import SocketIO

from ..core import _tkinter_guard  # noqa: F401

try:
    import pyautogui
    if pyautogui:
        pyautogui.FAILSAFE = False
        pyautogui.PAUSE = 0
except (Exception, SystemExit):
    pyautogui = None

# Safe console reconfigure for Windows Unicode emojis
stdout_reconfig = getattr(sys.stdout, 'reconfigure', None)
if callable(stdout_reconfig):
    stdout_reconfig(errors='replace')
stderr_reconfig = getattr(sys.stderr, 'reconfigure', None)
if callable(stderr_reconfig):
    stderr_reconfig(errors='replace')


def resource_path(relative):
    """Resolve a packaged resource path (works in source and frozen builds).

    Static assets live next to this module (``laptop_remote/static``) in both
    source and PyInstaller builds, so we anchor on ``__file__``.
    """
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative)


# Static assets live at ``laptop_remote/static`` — one level up from ``server/``.
_PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

app = Flask(__name__, static_folder=os.path.join(_PACKAGE_ROOT, 'static'))
app.secret_key = os.environ.get('LAPTOP_REMOTE_SECRET_KEY') or secrets.token_hex(32)
# Engine.IO's default is exact same-origin validation, including scheme and port.
app.config['MAX_CONTENT_LENGTH'] = 128 * 1024


@app.after_request
def private_response_headers(response):
    if request.path != '/' and not request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-store'
    if request.path == '/sw.js':
        response.headers['Cache-Control'] = 'no-cache'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


socketio = SocketIO(app, async_mode='threading', max_http_buffer_size=128 * 1024)

# Import the overlay after app/socketio so it can be shared everywhere.
from ..core.overlay import LaserOverlay  # noqa: E402
from ..core.auth import auth_lock, control_owner, token_valid  # noqa: E402
from ..core.input import release_remote_buttons  # noqa: E402

overlay = LaserOverlay()
active_authorized_sids = set()
sid_tokens = {}
client_connected_event = threading.Event()
overlay_owner = None


def add_authorized_sid(sid, token):
    with auth_lock:
        active_authorized_sids.add(sid)
        sid_tokens[sid] = token
        client_connected_event.set()


def release_controls(token=None):
    global overlay_owner
    release_remote_buttons(token)
    if token is None or overlay_owner == token:
        if overlay.available:
            overlay.set_blackout(False)
            overlay.hide()
        overlay_owner = None


def remove_authorized_sid(sid):
    with auth_lock:
        active_authorized_sids.discard(sid)
        token = sid_tokens.pop(sid, None)
        if token and token not in sid_tokens.values():
            release_controls(token)
        if not active_authorized_sids:
            client_connected_event.clear()


def clear_authorized_sids():
    with auth_lock:
        active_authorized_sids.clear()
        sid_tokens.clear()
        client_connected_event.clear()
        release_controls()


def prune_revoked_sids():
    """Remove revoked/expired connections before any telemetry broadcast."""
    with auth_lock:
        for sid, token in list(sid_tokens.items()):
            if not token_valid(token):
                remove_authorized_sid(sid)
                socketio.emit('state', {'authorized': False}, to=sid)


def broadcast_authorized(event, payload):
    with auth_lock:
        prune_revoked_sids()
        for sid in active_authorized_sids:
            socketio.emit(event, payload, to=sid)


def overlay_command(command, value=None):
    global overlay_owner
    if not overlay.available:
        return {'ok': False, 'error': 'Laser overlay unavailable'}
    owner = control_owner.get()
    if not overlay.visible and not overlay.blackout:
        overlay_owner = None
    if overlay_owner is not None and overlay_owner != owner:
        return {'ok': False, 'error': 'Overlay is controlled by another device'}
    if command == 'show':
        overlay_owner = owner
        overlay.show()
    elif command == 'hide':
        overlay.hide()
        if not overlay.blackout:
            overlay_owner = None
    elif command == 'move':
        if overlay_owner != owner:
            return {'ok': False, 'error': 'Pointer is not active'}
        overlay.move(*value)
    elif command == 'blackout':
        overlay_owner = owner if value else None
        overlay.set_blackout(value)
    return {'ok': True}
