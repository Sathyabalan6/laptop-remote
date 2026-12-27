"""Allow running the app with ``python -m laptop_remote``."""


from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
