"""Regression coverage for pairing, transport and control lifecycle defects."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest

from laptop_remote.core import auth, input as inp, network
from laptop_remote.server import app, socketio
from laptop_remote.server import discovery
from laptop_remote.server._app import active_authorized_sids, clear_authorized_sids


@pytest.fixture
def devices():
    auth.register_session('a' * 48, '192.168.1.10', 'Phone A')
    auth.register_session('b' * 48, '192.168.1.11', 'Phone B')
    yield 'a' * 48, 'b' * 48
    clear_authorized_sids()


def headers(token):
    return {'Authorization': 'Bearer ' + token}


def test_pairing_pin_single_use_under_concurrency():
    pin = auth.PAIRING_PIN
    gate = threading.Barrier(2)

    def pair():
        with app.test_client() as client:
            gate.wait(timeout=5)
            return client.post('/pair', json={'pin': pin}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: pair(), range(2)))
    assert sorted(results) == [200, 401]
    assert len(auth.VALID_TOKENS) == 1


def test_forget_self_does_not_revoke_other_device(devices):
    a, b = devices
    ws_a = socketio.test_client(app, auth={'token': a})
    ws_b = socketio.test_client(app, auth={'token': b})
    try:
        ws_a.get_received()
        ws_b.get_received()
        with app.test_client() as client:
            remote = {'REMOTE_ADDR': '192.168.1.10'}
            denied = client.post('/revoke', json={'device_id': b[:8]}, headers=headers(a), environ_overrides=remote)
            assert denied.status_code == 403
            response = client.post('/revoke', headers=headers(a), environ_overrides=remote)
            assert response.get_json()['ok']
        assert not auth.token_valid(a)
        assert auth.token_valid(b)
        assert len(active_authorized_sids) == 1
        assert any(e['name'] == 'state' and not e['args'][0]['authorized'] for e in ws_a.get_received())
        from laptop_remote.server._app import broadcast_authorized
        broadcast_authorized('battery_update', {'battery': 50})
        assert not ws_a.get_received()
        assert any(e['name'] == 'battery_update' for e in ws_b.get_received())
    finally:
        ws_a.disconnect()
        ws_b.disconnect()


def test_expiry_survives_restart(devices):
    a, b = devices
    auth.PAIRED_SESSIONS[a]['created_at'] = time.time() - auth.SESSION_TTL - 1
    auth._save_sessions_to_disk()
    assert not auth.token_valid(a)
    auth.VALID_TOKENS.clear()
    auth.PAIRED_SESSIONS.clear()
    auth._load_persisted_sessions()
    assert not auth.token_valid(a)
    assert auth.token_valid(b)


def test_concurrent_revoke_and_register_no_stale_snapshot(devices):
    a, b = devices
    with ThreadPoolExecutor(max_workers=2) as pool:
        f = pool.submit(auth.revoke_session, a)
        g = pool.submit(auth.register_session, 'c' * 48, '127.0.0.1')
        assert f.result()
        g.result()
    auth.VALID_TOKENS.clear()
    auth.PAIRED_SESSIONS.clear()
    auth._load_persisted_sessions()
    assert not auth.token_valid(a)
    assert auth.token_valid(b)
    assert auth.token_valid('c' * 48)


@pytest.mark.parametrize('route,body', [
    ('/mouse/move', {'dx': 'NaN'}),
    ('/mouse/scroll', {'dy': 'Infinity'}),
    ('/mouse/zoom', {'delta': 'NaN'}),
    ('/mouse/click', {'button': ['left']}),
    ('/key', {'action': []}),
    ('/text', {'text': ['bad']}),
    ('/volume', []),
])
def test_rest_rejects_bad_payload(devices, route, body):
    response = app.test_client().post(route, json=body, headers=headers(devices[0]))
    assert response.status_code == 400
    assert response.get_json()['ok'] is False


def test_websocket_invalid_payload_acks_failure(devices):
    ws = socketio.test_client(app, auth={'token': devices[0]})
    try:
        for event, body in [('mouse_move', {'dx': 'NaN'}), ('mouse_scroll', []),
                             ('key', {'action': []}), ('blackout', {'on': 'false'})]:
            assert ws.emit(event, body, callback=True)['ok'] is False
    finally:
        ws.disconnect()


def test_disconnect_releases_remote_mouse_button(devices, monkeypatch):
    down, up = MagicMock(), MagicMock()
    monkeypatch.setattr(inp.InputBackend, 'mouse_down', down)
    monkeypatch.setattr(inp.InputBackend, 'mouse_up', up)
    ws = socketio.test_client(app, auth={'token': devices[0]})
    assert ws.emit('mouse_click', {'button': 'left', 'action': 'down'}, callback=True)['ok']
    down.assert_called_once_with('left')
    ws.disconnect()
    up.assert_called_once_with('left')


def test_empty_preset_is_cached(monkeypatch):
    detector = MagicMock(return_value=None)
    monkeypatch.setattr(discovery, 'detect_active_preset', detector)
    monkeypatch.setattr(discovery, '_cached_preset_time', 0.0)
    monkeypatch.setattr(discovery, '_cached_preset', None)
    assert discovery.get_cached_preset() is None
    assert discovery.get_cached_preset() is None
    detector.assert_called_once()


def test_monitor_waits_between_active_cycles(monkeypatch):
    from laptop_remote.server import _app
    monkeypatch.setattr(discovery, 'active_authorized_sids', {'sid'})
    monkeypatch.setattr(discovery, 'client_connected_event', MagicMock())
    monkeypatch.setattr(discovery, 'prune_revoked_sids', lambda: None)
    monkeypatch.setattr(discovery, 'broadcast_authorized', lambda *args: None)
    monkeypatch.setattr(discovery, 'detect_active_preset', lambda: 'vlc')
    delay = MagicMock(side_effect=StopIteration)
    monkeypatch.setattr(discovery.time, 'sleep', delay)
    with pytest.raises(StopIteration):
        discovery.preset_monitor()
    delay.assert_called_once_with(2.0)
    assert not _app.sid_tokens


def test_service_worker_root_scope():
    response = app.test_client().get('/sw.js')
    assert response.status_code == 200
    assert response.headers['Service-Worker-Allowed'] == '/'
    assert response.headers['Cache-Control'] == 'no-cache'


def test_tls_certificate_contains_ip_and_mdns(tmp_path, monkeypatch):
    from cryptography import x509
    import ipaddress
    cert_path, key_path = str(tmp_path / 'cert.pem'), str(tmp_path / 'key.pem')
    monkeypatch.setattr(network, 'get_cert_paths', lambda: (cert_path, key_path))
    network.setup_ssl_context(ip='192.168.1.42')
    cert = x509.load_pem_x509_certificate((tmp_path / 'cert.pem').read_bytes())
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert x509.IPAddress(ipaddress.ip_address('192.168.1.42')) in names
    assert x509.DNSName('remotedeck.local') in names
    assert network.setup_ssl_context(ip='192.168.1.42') == (cert_path, key_path)



def test_malformed_presets_are_rejected(devices):
    response = app.test_client().post('/presets', json={'universal': {'play_pause': {'invalid': 'shape'}}}, headers=headers(devices[0]))
    assert response.status_code == 400
    assert not response.get_json()['ok']


def test_rate_limit_preserves_mouse_release(devices, monkeypatch):
    a, _ = devices
    monkeypatch.setattr(inp.InputBackend, 'mouse_down', lambda button: True)
    up = MagicMock()
    monkeypatch.setattr(inp.InputBackend, 'mouse_up', up)
    ws = socketio.test_client(app, auth={'token': a})
    try:
        assert ws.emit('mouse_click', {'button': 'left', 'action': 'down'}, callback=True)['ok']
        monkeypatch.setattr(auth, 'allow_control', lambda token: False)
        assert ws.emit('mouse_click', {'button': 'right', 'action': 'click'}, callback=True)['throttled']
        assert ws.emit('mouse_click', {'button': 'left', 'action': 'up'}, callback=True)['ok']
        up.assert_called_once_with('left')
    finally:
        ws.disconnect()
