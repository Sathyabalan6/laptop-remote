# Changelog

All notable changes to Laptop Remote are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Security & Stability

- Hardened session expiry, pairing rate limits, same-origin WebSocket controls, network discovery, and cross-platform input cleanup (PR #19).
- Switched certificate timestamps to `datetime.timezone.utc` for Python 3.10 compatibility and added `cryptography>=42` to runtime dependencies.
- Added thread-safe `_presets_lock`, schema validation (`_valid_presets`), and atomic `mkstemp` + `os.replace` writes in `core/config.py`.
- Tightened finite-number/boolean validation in input routes and gated `/screen/blackout` on an active socket.
- Added Python 3.13, strict `ruff check src/`, and release CI/wheel/Windows gates (PyPI publish now fails loudly instead of using `continue-on-error: true`).
- Added optional `LAPTOP_REMOTE_SECRET_KEY` environment variable override for Flask `app.secret_key`.

### Changed

- Improved responsive control deck layout, landscape support, touch targets, saved-tab restoration, pairing error visibility, accessible modal focus handling, and media/presentation controls; added Playwright UI regression tests in CI (PR #20).
- Unified user-facing `"Laptop Remote"` branding across the PWA manifest, system tray, mDNS service name, and service worker cache (`laptop-remote-shell-v4`). *(Kept `remotedeck.local` and `REMOTE_DECK_NAME` for backwards compatibility.)*
- Added `.gitignore` patterns for editor workspaces and OS metadata (PR #18).
- Added dark `color-scheme`, `touch-action: manipulation`, focus-visible safeguards, skip-link styling, overlay `visibility` / `overscroll-behavior` rules in `base.css`, and `prefers-reduced-motion` inertia guard in `trackpad.js`.

### Packaging & Testing

- Moved `presets.json` into `src/laptop_remote/` so it ships inside wheels, updated `scripts/laptop_remote_cli.spec`, added `MANIFEST.in`, and layered bundled defaults beneath user overrides in the OS config directory.
- Single-sourced package version in `pyproject.toml` via `[tool.setuptools.dynamic]` pointing to `laptop_remote.__version__`, and removed the duplicate `laptop_remote` console-script entry and stale `[tool.setuptools.data-files]`.
- Updated `README.md` and `docs/DOCUMENTATION.md` to match the package layout and preset resolution.
- Combined `tests/conftest.py` session isolation and desktop-input safety mocks, gated real X11 overlay test behind `ENABLE_REAL_X11_TESTS`, and added bundled-preset and preset-schema validation tests.

## [1.0.24] — 2026-10-24

### Changed

- Windows Per-Monitor DPI awareness, ANSI console processing, spec hiddenimport.
- One-thumb right-edge scroll rail with tactile haptic detent.
- Nested floating media deck on trackpad, calibrated haptics engine.

## [1.0.23] — 2026-10-10

### Changed

- One-thumb right-edge scroll rail with tactile haptic detent.

## [1.0.22] — 2026-10-08

### Changed

- Nested floating media deck on trackpad, calibrated haptics engine, touch-action: none on sliders.

## [1.0.21] — 2026-10-05

### Changed

- Reverted bad UI/UX changes, restored 6-digit PIN and steppers.

## [1.0.20] — 2026-10-04

### Changed

- UI/UX refinement pass, wide volume slider, PIN autofocus, WCAG contrast.

<!-- Older releases (1.0.3 through 1.0.19) not individually documented in this changelog. -->
