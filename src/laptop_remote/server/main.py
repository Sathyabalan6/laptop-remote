"""Server entry point: ``main()`` plus the standalone CLI argument parser."""

import contextlib
import sys
import threading

from .. import __version__
from ..core import auth as _auth
from ..core.auth import (
    auth_lock,
    generate_pairing_pin,
    revoke_all_sessions,
    set_pairing_pin,
)
from ..core.device import set_custom_device_name
from ..core.network import get_local_ip, setup_ssl_context
from ..core.window import detect_active_preset
from . import discovery
from ._app import (
    active_authorized_sids,
    app,
    clear_authorized_sids,
    overlay,
    socketio,
)


def main(custom_pin=None, ssl_enabled=False, ssl_cert=None,
         ssl_key=None, port=5000, tray_enabled=False, name=None,
         verbose=False, quiet=False, host="0.0.0.0"):
    """Start the Laptop Remote server (terminal/headless).

    Args:
        custom_pin: Optional six-digit PIN to set at startup (overrides env var).
        ssl_enabled: If True, enable HTTPS/TLS encryption.
        ssl_cert: Optional path to SSL certificate file.
        ssl_key: Optional path to SSL private key file.
        port: Port to bind (default: 5000).
        tray_enabled: If True, enable an optional system tray icon.
        name: Optional friendly device name (e.g. 'Vivobook').
    """
    if custom_pin:
        set_pairing_pin(custom_pin)
    if name:
        set_custom_device_name(name)

    if sys.platform.startswith('win'):
        with contextlib.suppress(Exception):
            import ctypes
            windll = getattr(ctypes, 'windll', None)
            if windll:
                handle = windll.kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
                mode = ctypes.c_ulong()
                if windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING

    try:
        import qrcode
    except ImportError:
        qrcode = None

    ip = get_local_ip() if host == "0.0.0.0" else host
    app.config["ADVERTISED_IP"] = ip
    ssl_context = None
    scheme = "http"
    if ssl_enabled:
        ssl_context = setup_ssl_context(ssl_cert, ssl_key, ip=ip)
        scheme = "https"

    port_str = f":{port}" if port != (443 if ssl_enabled else 80) else ""
    url = f"{scheme}://{ip}{port_str}"
    mdns_url = f"{scheme}://remotedeck.local{port_str}"

    # Start mDNS registration and the preset-change monitor.
    zeroconf_instance, service_info = (None, None) if ip.startswith("127.") else discovery.register_mdns(ip, port, ssl_enabled, mdns_url)
    threading.Thread(target=discovery.preset_monitor, daemon=True).start()

    if quiet:
        print(f"Server started at {url} · Pairing PIN: {_auth.PAIRING_PIN}")
    else:
        print("\n" + "=" * 52)
        print(f"  ⚡ LAPTOP REMOTE v{__version__} · TERMINAL EDITION")
        print("=" * 52)
        print(f"  🌐 Local URL      : {url}")
        if zeroconf_instance:
            print(f"  📢 mDNS Discovery : {mdns_url}")
        print(f"  🔒 Pairing PIN    : {_auth.PAIRING_PIN}")
        if ssl_enabled:
            print("  🛡️  Transport      : Encrypted (HTTPS / WSS)")
        else:
            print("  ⚠️  Transport      : Plaintext HTTP — trusted private Wi-Fi only; use --ssl for HTTPS")
        print("=" * 52 + "\n")

        if qrcode:
            with contextlib.suppress(Exception):
                qr = qrcode.QRCode(version=1, box_size=1, border=2)
                qr.add_data(url)
                qr.make(fit=True)
                qr.print_ascii(invert=True)
                print("\n  👉 Scan the QR code above with your phone to connect!\n")

    def get_companion_state():
        with auth_lock:
            clients_count = len(active_authorized_sids)
            current_pin = _auth.PAIRING_PIN
        return {
            'url': url,
            'pin': current_pin,
            'connected_count': clients_count,
            'active_profile': detect_active_preset() or 'Universal',
        }

    def _notify_revoked_clients(sids):
        from .state import build_state
        state = build_state(None)
        for sid in sids:
            socketio.emit('state', state, to=sid)

    def regenerate_pin_action():
        with auth_lock:
            revoke_all_sessions()
            _auth.PAIRING_PIN = generate_pairing_pin()
            new_pin = _auth.PAIRING_PIN
            sids_to_notify = list(active_authorized_sids)
            clear_authorized_sids()
        _notify_revoked_clients(sids_to_notify)
        return new_pin

    def revoke_all_action():
        with auth_lock:
            revoke_all_sessions()
            _auth.PAIRING_PIN = generate_pairing_pin()
            sids_to_notify = list(active_authorized_sids)
            clear_authorized_sids()
        _notify_revoked_clients(sids_to_notify)

    if tray_enabled or '--tray' in sys.argv:
        try:
            from ..core.tray import HAS_PYSTRAY, SystemTrayManager
            if HAS_PYSTRAY:
                tray = SystemTrayManager(
                    get_state_cb=get_companion_state,
                    regenerate_pin_cb=regenerate_pin_action,
                    revoke_cb=revoke_all_action,
                    quit_cb=lambda: sys.exit(0),
                )
                tray.start()
        except Exception as e:
            print(f"⚠️ System tray icon could not be launched: {e}")

    run_kwargs = {
        'host': host,
        'port': port,
        'debug': False,
        # Flask-SocketIO 5.x warns about the Werkzeug dev server being used in
        # production. For a LAN-only tool this is fine; we explicitly opt in.
        'allow_unsafe_werkzeug': True,
    }
    if ssl_context:
        run_kwargs['ssl_context'] = ssl_context

    try:
        overlay.start()
        socketio.run(app, **run_kwargs)
    finally:
        clear_authorized_sids()
        discovery.unregister_mdns(zeroconf_instance, service_info)
