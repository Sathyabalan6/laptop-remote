"""Unit tests for the CLI entry point, argument parsing, and logging configuration."""

import logging

from laptop_remote.cli import build_parser
from laptop_remote.core.logger import LOGGER_NAME, configure_logging  # type: ignore


class TestCliArguments:
    def test_default_arguments(self):
        parser = build_parser()
        args = parser.parse_args([])
        assert args.pin is None
        assert args.name is None
        assert args.port == 5000
        assert args.ssl is False
        assert args.tray is False
        assert args.verbose is False
        assert args.quiet is False

    def test_verbose_flag(self):
        parser = build_parser()
        args = parser.parse_args(["-v"])
        assert args.verbose is True
        assert args.quiet is False

    def test_quiet_flag(self):
        parser = build_parser()
        args = parser.parse_args(["--quiet"])
        assert args.quiet is True
        assert args.verbose is False

    def test_custom_port_and_name(self):
        parser = build_parser()
        args = parser.parse_args(["--port", "8080", "-n", "DeskTop"])
        assert args.port == 8080
        assert args.name == "DeskTop"

    def test_unknown_argument_raises(self):
        import pytest
        parser = build_parser()
        with pytest.raises(SystemExit):
            parser.parse_args(["--sssl"])


class TestConfigureLogging:
    def test_configure_logging_verbose(self):
        configure_logging(verbose=True, quiet=False)
        root_logger = logging.getLogger(LOGGER_NAME)
        assert root_logger.level == logging.DEBUG

    def test_configure_logging_quiet(self):
        configure_logging(verbose=False, quiet=True)
        root_logger = logging.getLogger(LOGGER_NAME)
        assert root_logger.level == logging.WARNING

    def test_configure_logging_default(self):
        configure_logging(verbose=False, quiet=False)
        root_logger = logging.getLogger(LOGGER_NAME)
        assert root_logger.level == logging.INFO


class TestCliMain:
    def test_invalid_port_rejected(self):
        import pytest
        from laptop_remote.cli import main

        with pytest.raises(SystemExit) as exc:
            main(["--port", "70000"])
        assert exc.value.code == 2

    def test_invalid_pin_rejected(self):
        import pytest
        from laptop_remote.cli import main

        for bad_pin in ("12345", "1234567", "12ab56", "١٢٣٤٥٦"):
            with pytest.raises(SystemExit) as exc:
                main(["--pin", bad_pin])
            assert exc.value.code == 2

    def test_mismatched_ssl_cert_and_key_rejected(self):
        import pytest
        from laptop_remote.cli import main

        with pytest.raises(SystemExit) as exc:
            main(["--ssl-cert", "cert.pem"])
        assert exc.value.code == 2

        with pytest.raises(SystemExit) as exc:
            main(["--ssl-key", "key.pem"])
        assert exc.value.code == 2

    def test_main_invokes_server_with_parsed_args(self, monkeypatch):
        from laptop_remote import cli, server

        captured = {}
        monkeypatch.setattr(server, "main", lambda **kwargs: captured.update(kwargs))

        rc = cli.main([
            "--pin", "654321",
            "--name", "Studio",
            "--host", "127.0.0.1",
            "--port", "8443",
            "--ssl-cert", "c.pem",
            "--ssl-key", "k.pem",
            "--tray",
            "--quiet",
        ])

        assert rc == 0
        assert captured["custom_pin"] == "654321"
        assert captured["name"] == "Studio"
        assert captured["host"] == "127.0.0.1"
        assert captured["port"] == 8443
        assert captured["ssl_enabled"] is True
        assert captured["ssl_cert"] == "c.pem"
        assert captured["ssl_key"] == "k.pem"
        assert captured["tray_enabled"] is True
        assert captured["quiet"] is True

    def test_main_handles_keyboard_interrupt(self, monkeypatch):
        from laptop_remote import cli, server

        def raise_interrupt(**kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(server, "main", raise_interrupt)
        assert cli.main([]) == 0

    def test_main_handles_address_in_use(self, monkeypatch, capsys):
        from laptop_remote import cli, server

        def raise_in_use(**kwargs):
            raise OSError(98, "Address already in use")

        monkeypatch.setattr(server, "main", raise_in_use)
        assert cli.main(["--port", "5050"]) == 1
        out = capsys.readouterr().out
        assert "5050" in out
        assert "5051" in out

    def test_main_handles_generic_os_error(self, monkeypatch, capsys):
        from laptop_remote import cli, server

        def raise_os_err(**kwargs):
            raise OSError("network unreachable")

        monkeypatch.setattr(server, "main", raise_os_err)
        assert cli.main([]) == 1
        assert "network unreachable" in capsys.readouterr().out

    def test_main_handles_unexpected_exception(self, monkeypatch, capsys):
        from laptop_remote import cli, server

        def raise_boom(**kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(server, "main", raise_boom)
        assert cli.main([]) == 1
        assert "boom" in capsys.readouterr().out
