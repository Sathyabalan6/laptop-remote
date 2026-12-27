"""REST endpoints for pairing, session management, and the local QR image."""

import io
import secrets

from flask import Response, jsonify, request, send_from_directory

from ..core import auth as _auth
from ..core.auth import (
    auth_lock,
    check_and_record_failed_ip,
    clear_failed_ip,
    generate_pairing_pin,
    get_active_sessions,
    is_ip_locked,
    is_localhost,
    register_session,
    revoke_session,
    token_valid,
    request_token,
    valid_pin,
)
from ..core.network import get_local_ip
from ..core.overlay import SCREEN_H, SCREEN_W
from ._app import (
    app,
    prune_revoked_sids,
    release_controls,
    overlay,
)
from .discovery import get_cached_preset


def _scheme_and_port():
    scheme = 'https' if request.is_secure else 'http'
    host_parts = request.host.split(':')
    port_str = (
        f":{host_parts[1]}"
        if len(host_parts) > 1 and host_parts[1] != ('443' if request.is_secure else '80')
        else ""
    )
    return scheme, port_str


@app.route('/')
def index():
    return send_from_directory(app.static_folder or 'static', 'index.html')


@app.route('/sw.js')
def service_worker():
    response = send_from_directory(app.static_folder, 'sw.js')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Service-Worker-Allowed'] = '/'
    return response


@app.route('/ping', methods=['GET'])
def ping():
    token = request_token()
    is_auth = token_valid(token)

    detected = get_cached_preset() if is_auth else None
    return jsonify({
        'ok': True,
        'authorized': is_auth,
        'detected_preset': detected,
        'screen_w': SCREEN_W,
        'screen_h': SCREEN_H,
        'overlay_available': overlay.available,
    })


@app.route('/pair', methods=['POST'])
def pair():
    client_ip = request.remote_addr or 'unknown'
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'ok': False, 'error': 'Expected JSON object'}), 400
    pin = data.get('pin')

    # Lock the rate-limit check, PIN comparison, registration and rotation together.
    with auth_lock:
        locked, remaining = is_ip_locked(client_ip)
        if locked:
            return jsonify({'ok': False, 'error': f"Too many failed attempts. Try again in {remaining} seconds."}), 429
        if valid_pin(pin) and secrets.compare_digest(pin, _auth.PAIRING_PIN):
            client_token = secrets.token_hex(24)
            dev_name = data.get('device_name')
            if not isinstance(dev_name, str) or not dev_name.strip():
                dev_name = request.headers.get('User-Agent', 'Phone')
            register_session(client_token, client_ip, dev_name[:64])
            old_pin = _auth.PAIRING_PIN
            while _auth.PAIRING_PIN == old_pin:
                _auth.PAIRING_PIN = generate_pairing_pin()
            clear_failed_ip(client_ip)
            print(f"Pairing successful. New PIN (for next device): {_auth.PAIRING_PIN}")
            return jsonify({'ok': True, 'token': client_token})

        allowed, lockout_secs = check_and_record_failed_ip(client_ip)
        if not allowed:
            return jsonify({'ok': False, 'error': f'Too many failed attempts. Locked out for {lockout_secs} seconds.'}), 429
        return jsonify({'ok': False, 'error': 'Invalid pairing PIN'}), 401


@app.route('/revoke', methods=['POST'])
def revoke():
    token = request_token()
    with auth_lock:
        if not token_valid(token):
            return jsonify({'ok': False, 'error': 'Unauthorized'}), 401
        data = request.get_json(silent=True)
        if data is not None and not isinstance(data, dict):
            return jsonify({'ok': False, 'error': 'Expected JSON object'}), 400
        data = data or {}
        target = data.get('device_id') or token
        # The phone can forget itself; only a locally paired host browser may revoke another device.
        if not isinstance(target, str):
            return jsonify({'ok': False, 'error': 'Invalid device ID'}), 400
        if target not in (token, token[:8]) and not is_localhost(request.remote_addr):
            return jsonify({'ok': False, 'error': 'Manage other devices from the host laptop'}), 403
        target = token if target == token[:8] else target
        target_token = next((t for t, d in _auth.PAIRED_SESSIONS.items()
                             if target in (t, d.get('id'))), target)
        try:
            revoked = revoke_session(target_token)
        finally:
            prune_revoked_sids()
            if not token_valid(target_token):
                release_controls(target_token)
        return jsonify({'ok': revoked, 'message': 'Device revoked' if revoked else 'Device not found'}), (200 if revoked else 404)


@app.route('/devices', methods=['GET'])
def list_devices():
    token = request_token()
    is_auth = token_valid(token)

    if not is_auth:
        return jsonify({'ok': False, 'error': 'Unauthorized'}), 401

    devices = get_active_sessions()
    if not is_localhost(request.remote_addr):
        devices = [device for device in devices if device['id'] == token[:8]]
    return jsonify({'ok': True, 'devices': devices})


@app.route('/qr.png')
def qr_image():
    if not is_localhost(request.remote_addr):
        return jsonify({'ok': False, 'error': 'Forbidden: QR code image is only accessible from localhost'}), 403
    try:
        import qrcode
        ip = app.config.get('ADVERTISED_IP') or get_local_ip()
        scheme, port_str = _scheme_and_port()
        url = f"{scheme}://{ip}{port_str}"
        qr = qrcode.QRCode(box_size=8, border=2)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color='#c1c1ff', back_color='#0c0e14')
        buf = io.BytesIO()
        img.save(buf, 'PNG')
        buf.seek(0)
        return Response(buf.getvalue(), mimetype='image/png')
    except Exception:
        return jsonify({'error': 'QR generation failed'}), 500
