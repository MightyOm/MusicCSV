"""Application entry point."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, ORG_NAME, __version__
from .gui.main_window import MainWindow
from .gui.theme import stylesheet

RESOURCES = Path(__file__).resolve().parent / "resources"
_log_file: Path | None = None
_in_excepthook = False


def _setup_logging() -> Path | None:
    """Log to a rotating file in the user's app-data folder (best effort)."""
    global _log_file
    try:
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        folder = Path(base or Path.home() / ".musiccsv") / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        _log_file = folder / "musiccsv.log"
        handler = logging.handlers.RotatingFileHandler(_log_file, maxBytes=500_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
    except OSError:
        _log_file = None
    return _log_file


def _excepthook(exc_type, exc, tb) -> None:
    """Show unexpected errors in a dialog instead of silently dying."""
    global _in_excepthook
    logging.getLogger(__name__).error("Unhandled exception", exc_info=(exc_type, exc, tb))
    if _in_excepthook or issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    _in_excepthook = True
    try:
        where = f"\n\nDetails were saved to:\n{_log_file}" if _log_file else ""
        box = QMessageBox(QMessageBox.Icon.Critical, APP_NAME, "Something unexpected went wrong.")
        box.setInformativeText(f"{exc_type.__name__}: {exc}{where}")
        box.setDetailedText("".join(traceback.format_exception(exc_type, exc, tb)))
        box.exec()
    finally:
        _in_excepthook = False


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    _setup_logging()

    if sys.platform == "win32":  # lets Windows show our icon on the taskbar
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MusicCSV.Exporter")
        except Exception:
            pass

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(ORG_NAME)
    app.setStyle("Fusion")  # identical behaviour on every platform; follows light/dark mode
    app.setStyleSheet(stylesheet())
    icon_path = RESOURCES / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    sys.excepthook = _excepthook

    window = MainWindow()
    window.show()

    # Files/folders given on the command line (also what "Open with…" passes).
    paths = [a for a in argv[1:] if os.path.exists(a)]
    if paths:
        QTimer.singleShot(0, lambda: window.start_scan(paths))
    return app.exec()
