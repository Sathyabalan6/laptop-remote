#!/usr/bin/env python3
"""Laptop Remote — Terminal / CLI entry point.

Runs the Laptop Remote server purely inside the terminal.

Usage:
    python -m laptop_remote [--pin 123456] [--port 5000] [--ssl] [--tray]
"""

import argparse
import ipaddress

try:
    from . import __version__
except ImportError:
    from laptop_remote import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="laptop-remote", description="Laptop Remote - Terminal Edition")
    parser.add_argument("--version", "-V", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--pin", default=None, help="Set a six-digit pairing PIN")
    parser.add_argument("--name", "-n", default=None, help="Friendly device name displayed in the remote header (e.g. 'Vivobook')")
    parser.add_argument("--host", type=ipaddress.IPv4Address, default=ipaddress.IPv4Address("0.0.0.0"), help="IPv4 bind address (127.0.0.1 for local-only)")
    parser.add_argument("--port", type=int, default=5000, help="Port to bind (default: 5000)")
    parser.add_argument("--ssl", action="store_true", help="Enable HTTPS/TLS encryption (auto-generates self-signed cert if none provided)")
    parser.add_argument("--ssl-cert", default=None, help="Path to SSL certificate (.pem/.crt)")
    parser.add_argument("--ssl-key", default=None, help="Path to SSL private key (.pem/.key)")
    parser.add_argument("--tray", action="store_true", help="Enable background system tray icon mode")
    parser.add_argument("--verbose", "-v", action="store_true", help="Enable verbose debug logging")
    parser.add_argument("--quiet", "-q", action="store_true", help="Silence non-error output and banners")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.pin is not None and (len(args.pin) != 6 or not args.pin.isascii() or not args.pin.isdigit()):
        parser.error("--pin requires six ASCII digits")
    if bool(args.ssl_cert) != bool(args.ssl_key):
        parser.error("--ssl-cert and --ssl-key must be supplied together")

    try:
        from .core.logger import configure_logging  # type: ignore
    except ImportError:
        from laptop_remote.core.logger import configure_logging  # type: ignore

    configure_logging(verbose=args.verbose, quiet=args.quiet)

    try:
        from .server import main as run_server  # type: ignore
    except ImportError:
        from laptop_remote.server import main as run_server  # type: ignore

    try:
        run_server(
            custom_pin=args.pin,
            name=args.name,
            ssl_enabled=args.ssl or bool(args.ssl_cert),
            host=str(args.host),
            ssl_cert=args.ssl_cert,
            ssl_key=args.ssl_key,
            port=args.port,
            tray_enabled=args.tray,
            verbose=args.verbose,  # type: ignore
            quiet=args.quiet,  # type: ignore
        )
    except KeyboardInterrupt:
        print("\n\n👋 Server stopped by user (Ctrl+C). Goodbye!\n")
        return 0
    except OSError as e:
        if "Address already in use" in str(e) or getattr(e, "errno", None) in (98, 10048):
            print(f"\n❌ Port {args.port} is already in use by another running app or instance.")
            print(f"   Try starting on a different port:  laptop-remote --port {args.port + 1}\n")
            return 1
        print(f"\n❌ Network / OS error: {e}\n")
        return 1
    except Exception as e:
        print(f"\n❌ Server error: {e}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
