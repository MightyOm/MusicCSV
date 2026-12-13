"""Convenience launcher: ``python run.py`` (also the PyInstaller entry point)."""

from musiccsv.app import main

if __name__ == "__main__":
    raise SystemExit(main())
