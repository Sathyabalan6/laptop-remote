import contextlib
import json
import os
import secrets
import tempfile
import threading
import time
from contextvars import ContextVar
from functools import wraps

from flask import jsonify, request, session

from .logger import logger

auth_lock = threading.RLock()
VALID_TOKENS = set()
PAIRED_SESSIONS = {}
SESSION_TTL = 30 * 24 * 60 * 60
control_owner = ContextVar("control_owner", default=None)
_control_limits = {}

def generate_pairing_pin():
    """Always generates a fresh random 6-digit PIN (used for rotation after pairing)."""
    return f"{secrets.randbelow(900000) + 100000}"

# At startup only: honour LAPTOP_REMOTE_PIN env var for a fixed/custom PIN.
_env_pin = os.environ.get('LAPTOP_REMOTE_PIN', '').strip()
def valid_pin(pin):
    return isinstance(pin, str) and len(pin) == 6 and pin.isascii() and pin.isdigit()


PAIRING_PIN = _env_pin if valid_pin(_env_pin) else generate_pairing_pin()
if _env_pin and not valid_pin(_env_pin):
    logger.warning("Ignoring invalid LAPTOP_REMOTE_PIN: expected six ASCII digits")

def set_pairing_pin(pin):
    """Override the pairing PIN (called once at startup for --pin CLI arg)."""
    global PAIRING_PIN
    if not valid_pin(pin):
        raise ValueError("Pairing PIN must contain exactly six ASCII digits")
    with auth_lock:
        PAIRING_PIN = pin


def is_localhost(addr):
    """Check whether a client address is on localhost/loopback."""
    if not addr:
        return False
    return addr in ('127.0.0.1', '::1', 'localhost')


failed_attempts_by_ip = {}
ip_rate_lock = threading.Lock()
_global_failed_attempts = 0
_global_last_attempt = 0.0
_global_lockout_until = 0.0


def _cleanup_expired_ips(now):
    """Purge stale rate-limiting records (older than 10 minutes). Must be called with ip_rate_lock held."""
    stale_keys = [
        ip for ip, rec in failed_attempts_by_ip.items()
        if now >= rec.get('lockout_until', 0.0) and (now - rec.get('last_attempt', 0.0) > 600.0)
    ]
    for k in stale_keys:
        failed_attempts_by_ip.pop(k, None)


def reset_rate_limits():
    """Reset all per-IP and global rate limiting records (useful for test isolation)."""
    global _global_failed_attempts, _global_last_attempt, _global_lockout_until
    with ip_rate_lock:
        failed_attempts_by_ip.clear()
        _global_failed_attempts = 0
        _global_last_attempt = 0.0
        _global_lockout_until = 0.0


def is_ip_locked(ip):
    """Check if an IP address or the global server is currently locked out from pairing attempts."""
    now = time.time()
    with ip_rate_lock:
        if not is_localhost(ip) and now < _global_lockout_until:
            return True, int(_global_lockout_until - now)

        rec = failed_attempts_by_ip.get(ip)
        if not rec:
            return False, 0
        if now < rec.get('lockout_until', 0.0):
            return True, int(rec['lockout_until'] - now)
        return False, 0


def check_and_record_failed_ip(ip):
    """Record a failed pairing attempt. Enforces both per-IP and LAN-wide global lockout.

    Returns (allowed: bool, lockout_secs: int).
    """
    global _global_failed_attempts, _global_last_attempt, _global_lockout_until
    now = time.time()
    with ip_rate_lock:
        if not is_localhost(ip):
            if now < _global_lockout_until:
                return False, int(_global_lockout_until - now)

            # Reset global brute-force window if last failed attempt was over 5 minutes ago
            if (now - _global_last_attempt) > 300.0:
                _global_failed_attempts = 0

            _global_last_attempt = now
            _global_failed_attempts += 1

            # Global brute-force guard: 15 failed PIN guesses LAN-wide triggers a 60s global lockout
            if _global_failed_attempts >= 15:
                _global_lockout_until = now + 60.0
                _global_failed_attempts = 0
                return False, 60

        if len(failed_attempts_by_ip) > 100:
            _cleanup_expired_ips(now)

        rec = failed_attempts_by_ip.setdefault(ip, {
            'attempts': 0,
            'last_attempt': now,
            'lockout_until': 0.0,
            'lockout_duration': 30.0
        })

        if now < rec['lockout_until']:
            return False, int(rec['lockout_until'] - now)

        # Reset per-IP attempts if last failure was over 5 minutes ago
        if (now - rec['last_attempt']) > 300.0:
            rec['attempts'] = 0
            rec['lockout_duration'] = 30.0

        rec['last_attempt'] = now
        rec['attempts'] += 1

        if rec['attempts'] >= 5:
            duration = rec.get('lockout_duration', 30.0)
            rec['lockout_until'] = now + duration
            rec['attempts'] = 0
            rec['lockout_duration'] = min(300.0, duration * 2.0)
            return False, int(duration)

        return True, 0

def clear_failed_ip(ip):
    with ip_rate_lock:
        failed_attempts_by_ip.pop(ip, None)

def _get_sessions_file_path():
    try:
        from .config import get_user_data_dir
        return os.path.join(get_user_data_dir(), 'sessions.json')
    except Exception:
        return None


def _save_sessions_to_disk():
    """Serialize mutations and atomic disk writes under the same reentrant lock."""
    with auth_lock:
        path = _get_sessions_file_path()
        if not path:
            return
        temp_path = None
        try:
            fd, temp_path = tempfile.mkstemp(prefix=".sessions-", dir=os.path.dirname(path))
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump({'tokens': list(VALID_TOKENS), 'sessions': PAIRED_SESSIONS}, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, path)
        except OSError as e:
            logger.error("Could not persist session changes: %s", e)
            raise
        finally:
            if temp_path:
                with contextlib.suppress(OSError):
                    os.unlink(temp_path)


def token_valid(token):
    """Validate type and absolute lifetime; in-memory test/legacy tokens remain compatible."""
    with auth_lock:
        if not isinstance(token, str) or token not in VALID_TOKENS:
            return False
        data = PAIRED_SESSIONS.get(token)
        if data is None:
            return True
        created = data.get('created_at')
        return isinstance(created, (int, float)) and 0 <= time.time() - created < SESSION_TTL


def allow_control(token):
    """Bound an authorized client's request rate while allowing normal 60fps gestures."""
    now = time.monotonic()
    with auth_lock:
        allowance, last = _control_limits.get(token, (240.0, now))
        allowance = min(240.0, allowance + max(0.0, now - last) * 180.0)
        if allowance < 1:
            _control_limits[token] = (allowance, now)
            return False
        _control_limits[token] = (allowance - 1, now)
        return True


def request_token():
    data = request.get_json(silent=True)
    token = request.headers.get('Authorization') or (data.get('token') if isinstance(data, dict) else None)
    return token.removeprefix('Bearer ') if isinstance(token, str) else None


def _load_persisted_sessions():
    """Load previously paired tokens and sessions from disk on startup."""
    path = _get_sessions_file_path()
    if not path or not os.path.exists(path):
        return
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            tokens = data.get('tokens')
            sessions = data.get('sessions')
            if isinstance(tokens, list) and isinstance(sessions, dict):
                with auth_lock:
                    for k in tokens:
                        if not isinstance(k, str):
                            continue
                        v = sessions.get(k)
                        if not isinstance(v, dict):
                            continue
                        created = v.get('created_at')
                        if isinstance(created, (int, float)) and 0 <= time.time() - created < SESSION_TTL:
                            VALID_TOKENS.add(k)
                            PAIRED_SESSIONS[k] = v
    except Exception as e:
        logger.debug(f"Error loading persisted sessions: {e}")


# Populate stored tokens on startup
_load_persisted_sessions()


def register_session(token, client_ip, device_name="Phone"):
    """Register a new device and persist it atomically."""
    with auth_lock:
        VALID_TOKENS.add(token)
        PAIRED_SESSIONS[token] = {
            'id': token[:8],
            'device_name': device_name or 'Phone',
            'ip': client_ip or 'unknown',
            'created_at': time.time(),
            'last_seen': time.time(),
        }
        try:
            _save_sessions_to_disk()
        except OSError:
            VALID_TOKENS.discard(token)
            PAIRED_SESSIONS.pop(token, None)
            raise


def touch_session(token):
    """Update last seen timestamp for an active session."""
    with auth_lock:
        if token in PAIRED_SESSIONS:
            PAIRED_SESSIONS[token]['last_seen'] = time.time()


def resolve_session_token(token_or_id):
    """Resolve a full token or 8-char session ID to its stored token."""
    with auth_lock:
        target = next((tok for tok, data in PAIRED_SESSIONS.items()
                       if tok == token_or_id or data.get('id') == token_or_id), None)
        if target is None and isinstance(token_or_id, str) and token_or_id in VALID_TOKENS:
            return token_or_id
        return target


def revoke_session(token_or_id):
    """Revoke one session and persist the reduced token set before returning."""
    with auth_lock:
        target = resolve_session_token(token_or_id)
        if target is None:
            return False
        VALID_TOKENS.discard(target)
        PAIRED_SESSIONS.pop(target, None)
        _control_limits.pop(target, None)
        _save_sessions_to_disk()
        return True


def revoke_all_sessions():
    """Revoke everything under the same lock used by registration."""
    with auth_lock:
        VALID_TOKENS.clear()
        PAIRED_SESSIONS.clear()
        _control_limits.clear()
        _save_sessions_to_disk()


def get_active_sessions():
    """Return a list of currently paired and authorized device sessions."""
    with auth_lock:
        return [
            {
                'id': data.get('id', tok[:8]),
                'device_name': data.get('device_name', 'Device'),
                'ip': data.get('ip', 'unknown'),
                'created_at': data.get('created_at', 0),
                'last_seen': data.get('last_seen', 0),
            }
            for tok, data in PAIRED_SESSIONS.items()
            if token_valid(tok)
        ]

def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request_token()
        # shortcut: auth_lock serializes revoke with control actions; split only if audio/input moves off the lock.
        with auth_lock:
            if not token_valid(token):
                return jsonify({'ok': False, 'error': 'Unauthorized'}), 401
            data = request.get_json(silent=True)
            release = request.path in ('/mouse/stop', '/pointer/off') or (
                isinstance(data, dict) and (
                    (request.path == '/mouse/click' and data.get('action') == 'up') or
                    (request.path == '/screen/blackout' and data.get('on') is False)))
            if request.method == 'POST' and not release and not allow_control(token):
                return jsonify({'ok': False, 'error': 'Command rate limit exceeded'}), 429
            touch_session(token)
            owner = control_owner.set(token)
            try:
                return f(*args, **kwargs)
            except (ValueError, TypeError, OverflowError):
                return jsonify({'ok': False, 'error': 'Invalid input'}), 400
            finally:
                control_owner.reset(owner)
    return decorated


def socket_require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        token = session.get('token')
        with auth_lock:
            if not token_valid(token):
                return {'ok': False, 'error': 'Unauthorized'}
            data = args[0] if args else None
            release = f.__name__ in ('ws_mouse_stop', 'ws_pointer_off') or (
                isinstance(data, dict) and (
                    (f.__name__ == 'ws_mouse_click' and data.get('action') == 'up') or
                    (f.__name__ == 'ws_blackout' and data.get('on') is False)))
            if not release and not allow_control(token):
                return {'ok': False, 'throttled': True}
            touch_session(token)
            owner = control_owner.set(token)
            try:
                result = f(*args, **kwargs)
                return result if result is not None else {'ok': True}
            except (ValueError, TypeError, OverflowError):
                return {'ok': False, 'error': 'Invalid input'}
            finally:
                control_owner.reset(owner)
    return wrapper
