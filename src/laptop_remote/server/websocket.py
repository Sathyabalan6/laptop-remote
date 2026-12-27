"""Socket.IO event handlers (mouse, key, text, pointer, volume, blackout)."""

import struct

from flask import request, session
from flask_socketio import emit

from ..core.audio import set_volume, toggle_mute
from ..core.auth import auth_lock, socket_require_auth, token_valid, touch_session
from ..core.input import (
    finite_number,
    handle_key,
    handle_mouse_click,
    handle_mouse_move,
    handle_mouse_scroll,
    handle_mouse_stop,
    handle_mouse_zoom,
    handle_text_input,
)
from ..core.overlay import SCREEN_H, SCREEN_W
from ._app import (
    add_authorized_sid,
    broadcast_authorized,
    overlay_command,
    remove_authorized_sid,
    socketio,
)
from .state import build_state


def payload(data):
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError('Expected JSON object')
    return data


@socketio.on('connect')
def on_connect(auth):
    token = auth.get('token') if isinstance(auth, dict) else None
    if isinstance(token, str):
        token = token.removeprefix('Bearer ')
    with auth_lock:
        valid = token_valid(token)
        session['token'] = token if valid else None
        if valid:
            add_authorized_sid(request.sid, token)
            touch_session(token)
        emit('state', build_state(session['token']))


@socketio.on('disconnect')
def on_disconnect(reason=None):
    remove_authorized_sid(request.sid)


@socketio.on('get_battery')
@socket_require_auth
def ws_get_battery(data=None):
    from ..core.power import get_battery_percent
    emit('battery_update', {'battery': get_battery_percent()})


@socketio.on('volume_set')
@socket_require_auth
def ws_volume_set(data=None):
    res = set_volume(max(0, finite_number(payload(data).get('volume', 50), 100)))
    broadcast_authorized('audio_state', res)
    return res


@socketio.on('volume_toggle_mute')
@socket_require_auth
def ws_volume_toggle_mute(data=None):
    res = toggle_mute()
    broadcast_authorized('audio_state', res)
    return res


@socketio.on('mouse_move')
@socket_require_auth
def ws_mouse_move(data=None):
    if isinstance(data, (bytes, bytearray, memoryview)):
        if len(data) != 6:
            return {'ok': False, 'error': 'Invalid mouse frame'}
        dx, dy, sens = struct.unpack('<hhh', bytes(data))
        return handle_mouse_move(dx / 10.0, dy / 10.0, max(0.1, sens / 10.0))
    data = payload(data)
    return handle_mouse_move(finite_number(data.get('dx', 0)), finite_number(data.get('dy', 0)),
                             finite_number(data.get('sens', 1)))


@socketio.on('mouse_stop')
@socket_require_auth
def ws_mouse_stop(data=None):
    return handle_mouse_stop()


@socketio.on('mouse_click')
@socket_require_auth
def ws_mouse_click(data=None):
    data = payload(data)
    return handle_mouse_click(data.get('button', 'left'), data.get('action', 'click'))


@socketio.on('mouse_scroll')
@socket_require_auth
def ws_mouse_scroll(data=None):
    return handle_mouse_scroll(finite_number(payload(data).get('dy', 0)))


@socketio.on('mouse_zoom')
@socket_require_auth
def ws_mouse_zoom(data=None):
    return handle_mouse_zoom(finite_number(payload(data).get('delta', 0)))


@socketio.on('key')
@socket_require_auth
def ws_key(data=None):
    data = payload(data)
    return handle_key(data.get('action'), data.get('preset', 'universal'))


@socketio.on('text')
@socket_require_auth
def ws_text(data=None):
    data = payload(data)
    return handle_text_input(data.get('text', ''), data.get('press_enter', False))


@socketio.on('pointer_on')
@socket_require_auth
def ws_pointer_on(data=None):
    return overlay_command('show')


@socketio.on('pointer_off')
@socket_require_auth
def ws_pointer_off(data=None):
    return overlay_command('hide')


@socketio.on('blackout')
@socket_require_auth
def ws_blackout(data=None):
    on = payload(data).get('on', False)
    if not isinstance(on, bool):
        raise ValueError('Expected boolean')
    return overlay_command('blackout', on)


@socketio.on('pointer_move')
@socket_require_auth
def ws_pointer_move(data=None):
    data = payload(data)
    x = max(0, min(SCREEN_W - 1, finite_number(data.get('x', 0))))
    y = max(0, min(SCREEN_H - 1, finite_number(data.get('y', 0))))
    return overlay_command('move', (x, y))
