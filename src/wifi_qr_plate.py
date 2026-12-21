"""Thin CLI wrapper delegating to `wifi_plate.cli:main`."""

from wifi_plate.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
