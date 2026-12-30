"""Network discovery (mDNS/Zeroconf) and active-preset change monitor."""

import contextlib
import socket as _socket
import time
from typing import Any

from .. import __version__
from ..core.auth import auth_lock
from ..core.logger import logger
from ..core.power import get_battery_percent
from ..core.window import detect_active_preset
from ._app import active_authorized_sids, broadcast_authorized, client_connected_event, prune_revoked_sids

ServiceInfo: Any = None
Zeroconf: Any = None
HAS_ZEROCONF = False

try:
    from zeroconf import ServiceInfo, Zeroconf
    HAS_ZEROCONF = True
except ImportError:
    pass


def register_mdns(ip, port, ssl_enabled, mdns_url):
    """Register the mDNS/Zeroconf service. Returns (instance, service_info)."""
    if not HAS_ZEROCONF:
        return None, None
    try:
        zeroconf_instance = Zeroconf()
        desc = {'version': __version__}
        service_type = "_https._tcp.local." if ssl_enabled else "_http._tcp.local."
        service_info = ServiceInfo(
            service_type,
            f"Laptop Remote.{service_type}",
            addresses=[_socket.inet_aton(ip)],
            port=port,
            properties=desc,
            server="remotedeck.local.",
        )
        zeroconf_instance.register_service(service_info)
        print(f"📢 mDNS/Zeroconf active: discoverable at {mdns_url}/\n")
        return zeroconf_instance, service_info
    except Exception as e:
        print(f"⚠️ Failed to start mDNS: {e}\n")
        return None, None


def unregister_mdns(zeroconf_instance, service_info):
    if not (HAS_ZEROCONF and zeroconf_instance):
        return
    with contextlib.suppress(Exception):
        print("🧹 Unregistering mDNS Zeroconf service...")
        zeroconf_instance.unregister_service(service_info)
        zeroconf_instance.close()


_cached_preset = None
_cached_preset_time = 0.0


def get_cached_preset(max_age: float = 4.0):
    """Return the cached active preset, refreshing only if stale."""
    global _cached_preset, _cached_preset_time
    now = time.monotonic()
    if _cached_preset_time and (now - _cached_preset_time) < max_age:
        return _cached_preset
    try:
        p = detect_active_preset()
        _cached_preset = p
        _cached_preset_time = now
        return p
    except Exception:
        return _cached_preset


def preset_monitor():
    """Poll the active-window preset and battery status, broadcasting changes to authorized clients."""
    global _cached_preset, _cached_preset_time
    last_preset = None
    last_battery = None
    battery_poll_counter = 0

    while True:
        # Event-driven sleep: blocks indefinitely with 0% CPU when no clients are connected
        client_connected_event.wait()

        with auth_lock:
            prune_revoked_sids()
            if not active_authorized_sids:
                client_connected_event.clear()
                continue

        try:
            p = detect_active_preset()
            _cached_preset = p
            _cached_preset_time = time.monotonic()
            if p != last_preset:
                last_preset = p
                broadcast_authorized('preset_changed', {'preset': p or 'universal'})
        except Exception as e:
            logger.debug(f"preset monitor: {e}")

        # Check battery status every 4 seconds (every 2 cycles)
        battery_poll_counter += 1
        if battery_poll_counter >= 2:
            battery_poll_counter = 0
            try:
                b = get_battery_percent()
                if b != last_battery:
                    last_battery = b
                    broadcast_authorized('battery_update', {'battery': b})
            except Exception as e:
                logger.debug(f"battery monitor: {e}")

        # A set Event.wait() returns immediately; sleep between active passes.
        time.sleep(2.0)
