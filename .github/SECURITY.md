# Security Policy

## ⚠️ Important: This is a LAN-only tool

Laptop Remote is designed to be used **on a trusted local network** (home Wi-Fi,
a phone hotspot, etc.). It is **not** intended to be exposed to the public
internet.

By default it:

- Serves plaintext HTTP (use `--ssl` for HTTPS/WSS).
- Uses the Werkzeug development server (`allow_unsafe_werkzeug=True`), which is
  not a hardened production server.
- Restricts browser Socket.IO connections to the same origin (scheme, host, and port).

**Do not port-forward this server to the internet.** If you need remote access,
put it behind a VPN (WireGuard/Tailscale) instead.

## Security model

- A random 6-digit **pairing PIN** is required to obtain a session token.
- PIN entry is **rate-limited** per IP and globally, with escalating lockouts.
- The PIN is single-use and **rotates atomically** after each successful pairing.
- All control endpoints require a **bearer token**; paired sessions expire 30 days after creation.
- Phones can revoke their own sessions. Manage other sessions from the paired host browser or revoke all from the host tray.
- Revoked/expired sessions stop receiving telemetry and lose control; held buttons and overlays are released when their controlling connection closes.
- Session files are stored with restricted permissions on POSIX. Browser tokens remain in local storage: only pair trusted devices.
- Use `--host 127.0.0.1` to bind locally or `--host <LAN-IP>` to select a specific interface.
- HTTPS auto-generated certificates contain the LAN IP and mDNS name, but are self-signed. Trust the certificate on each device or provide a trusted certificate and private key with `--ssl-cert` / `--ssl-key`. Never ignore certificate warnings on an untrusted network.
- The QR image endpoint is restricted to **localhost**.

## Reporting a vulnerability

If you discover a security issue, please **do not open a public issue**.

Instead, report it privately via GitHub's
[Security Advisories](https://github.com/Sathyabalan6/laptop-remote/security/advisories/new)
("Report a vulnerability"), or contact the maintainer directly.

Please include:

- A description of the issue and its impact
- Steps to reproduce
- The version/commit affected

We will acknowledge your report as soon as possible and work with you on a fix
and coordinated disclosure.

## Supported versions

The latest release on the `main` branch is supported with security fixes.
