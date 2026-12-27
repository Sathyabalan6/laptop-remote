"""REST endpoints for mouse, keyboard, text, pointer, and volume control."""

from flask import jsonify, request

from ..core.audio import get_volume, set_volume, toggle_mute
from ..core.auth import control_owner, require_auth
from ..core.config import load_presets, save_presets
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
from ._app import app, broadcast_authorized, overlay_command, sid_tokens


def json_payload():
    data = request.get_json(silent=True)
    if data is None and not request.data:
        return {}
    if not isinstance(data, dict):
        raise ValueError('Expected JSON object')
    return data


def result(value=None):
    payload = value if isinstance(value, dict) else {'ok': value is not False}
    return jsonify(payload), (200 if payload.get('ok') else 400)


@app.route('/key', methods=['POST'])
@require_auth
def key():
    data = json_payload()
    return result(handle_key(data.get('action'), data.get('preset', 'universal')))


@app.route('/text', methods=['POST'])
@require_auth
def text_input():
    data = json_payload()
    return result(handle_text_input(data.get('text', ''), data.get('press_enter', False)))


@app.route('/mouse/move', methods=['POST'])
@require_auth
def mouse_move():
    data = json_payload()
    return result(handle_mouse_move(finite_number(data.get('dx', 0)),
                                    finite_number(data.get('dy', 0)),
                                    finite_number(data.get('sens', 1))))


@app.route('/mouse/stop', methods=['POST'])
@require_auth
def mouse_stop():
    return result(handle_mouse_stop())


@app.route('/mouse/click', methods=['POST'])
@require_auth
def mouse_click():
    data = json_payload()
    if data.get('action') == 'down' and control_owner.get() not in sid_tokens.values():
        return jsonify({'ok': False, 'error': 'Holding a mouse button requires a live socket'}), 409
    return result(handle_mouse_click(data.get('button', 'left'), data.get('action', 'click')))


@app.route('/mouse/scroll', methods=['POST'])
@require_auth
def mouse_scroll():
    return result(handle_mouse_scroll(finite_number(json_payload().get('dy', 0))))


@app.route('/mouse/zoom', methods=['POST'])
@require_auth
def mouse_zoom():
    return result(handle_mouse_zoom(finite_number(json_payload().get('delta', 0))))


@app.route('/pointer/on', methods=['POST'])
@require_auth
def pointer_on():
    if control_owner.get() not in sid_tokens.values():
        return jsonify({'ok': False, 'error': 'Pointer requires a live socket'}), 409
    return result(overlay_command('show'))


@app.route('/pointer/off', methods=['POST'])
@require_auth
def pointer_off():
    return result(overlay_command('hide'))


@app.route('/pointer/move', methods=['POST'])
@require_auth
def pointer_move():
    data = json_payload()
    x = max(0, min(SCREEN_W - 1, finite_number(data.get('x', 0))))
    y = max(0, min(SCREEN_H - 1, finite_number(data.get('y', 0))))
    return result(overlay_command('move', (x, y)))


@app.route('/screen/blackout', methods=['POST'])
@require_auth
def screen_blackout():
    on = json_payload().get('on', False)
    if not isinstance(on, bool):
        raise ValueError('Expected boolean')
    if on and control_owner.get() not in sid_tokens.values():
        return jsonify({'ok': False, 'error': 'Blackout requires a live socket'}), 409
    return result(overlay_command('blackout', on))


@app.route('/volume', methods=['GET', 'POST'])
@require_auth
def volume_api():
    if request.method == 'GET':
        return jsonify(get_volume())
    data = json_payload()
    if data.get('action') == 'toggle_mute' or data.get('mute') is True:
        res = toggle_mute()
    elif 'volume' in data:
        res = set_volume(max(0, finite_number(data['volume'], 100)))
    else:
        return jsonify(get_volume())
    broadcast_authorized('audio_state', res)
    return jsonify(res)


@app.route('/presets', methods=['GET', 'POST'])
@require_auth
def presets_api():
    if request.method == 'GET':
        return jsonify(load_presets())
    data = json_payload()
    if not isinstance(data, dict):
        return jsonify({'ok': False, 'error': 'Invalid presets JSON'}), 400
    ok = save_presets(data)
    return jsonify({'ok': ok}), (200 if ok else 400)
