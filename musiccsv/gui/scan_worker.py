"""Background thread that scans files so the window never freezes."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Signal

from ..core.scanner import discover_audio_files, read_tracks_in_batches

log = logging.getLogger(__name__)


@dataclass
class ScanSummary:
    found: int = 0  # audio files discovered (before reading tags)
    added: int = 0  # tracks handed to the table
    already_loaded: int = 0
    unsupported: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # unreadable folders, missing paths
    unreadable: list[tuple[str, str]] = field(default_factory=list)  # (path, reason)
    cancelled: bool = False
    fatal: str = ""

    @property
    def has_report(self) -> bool:
        return bool(self.unsupported or self.problems or self.fatal)


class ScanWorker(QThread):
    """Finds audio files, then reads their tags in batches.

    Signals are delivered to the GUI thread automatically by Qt.
    """

    discovery_progress = Signal(int)  # files found so far
    progress = Signal(int, int)  # tags read, total
    batch_ready = Signal(list)  # list[Track]
    scan_finished = Signal(object)  # ScanSummary

    def __init__(
        self,
        inputs: list[str],
        *,
        recursive: bool,
        guess_missing_info: bool,
        use_folders: bool,
        known_paths: set[str],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._inputs = inputs
        self._recursive = recursive
        self._guess = guess_missing_info
        self._use_folders = use_folders
        self._known = known_paths
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # executed in the worker thread
        summary = ScanSummary()
        try:
            found = discover_audio_files(
                self._inputs,
                recursive=self._recursive,
                known=self._known,
                is_cancelled=self._cancel.is_set,
                progress=self.discovery_progress.emit,
            )
            summary.found = len(found.paths)
            summary.unsupported = found.unsupported
            summary.problems = found.problems
            summary.already_loaded = found.already_loaded

            total = len(found.paths)
            done = 0
            self.progress.emit(0, total)
            for batch in read_tracks_in_batches(
                found.paths,
                guess_missing_info=self._guess,
                use_folders=self._use_folders,
                is_cancelled=self._cancel.is_set,
            ):
                done += len(batch)
                summary.added += len(batch)
                summary.unreadable.extend((t.path, t.error) for t in batch if t.error)
                self.batch_ready.emit(batch)
                self.progress.emit(done, total)
            summary.cancelled = self._cancel.is_set()
        except Exception as exc:  # never let a worker crash take the app down
            log.exception("Scan failed")
            summary.fatal = f"{type(exc).__name__}: {exc}"
        finally:
            self.scan_finished.emit(summary)
