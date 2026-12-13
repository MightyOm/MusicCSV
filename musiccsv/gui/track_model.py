"""Qt table model that holds the scanned tracks, plus a filtering proxy.

The model is *virtual*: Qt only asks for the cells currently on screen, so a
library of 100,000+ tracks stays smooth. Duplicate counts are maintained
incrementally so flagging duplicates never needs a full re-scan on every edit.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QApplication

from ..core.models import Track, describe_quality, format_duration
from ..core.scanner import path_key
from ..core.text_utils import clean_text, normalize_isrc

SORT_ROLE = Qt.ItemDataRole.UserRole + 1


@dataclass(frozen=True)
class Column:
    key: str
    title: str
    editable: bool = False
    width: int = 120
    visible: bool = True  # default visibility (users can change it)
    numeric: bool = False


COLUMNS: tuple[Column, ...] = (
    Column("title", "Title", editable=True, width=260),
    Column("artist", "Artist", editable=True, width=200),
    Column("album", "Album", editable=True, width=210),
    Column("album_artist", "Album artist", editable=True, width=160, visible=False),
    Column("track_number", "#", editable=True, width=50, visible=False, numeric=True),
    Column("year", "Year", editable=True, width=62, numeric=True),
    Column("genre", "Genre", editable=True, width=110, visible=False),
    Column("isrc", "ISRC", editable=True, width=120, visible=False),
    Column("duration", "Length", width=64, numeric=True),
    Column("audio_format", "Format", width=62),
    Column("status", "Status", width=170),
    Column("path", "File", width=320),
)
COLUMN_INDEX = {c.key: i for i, c in enumerate(COLUMNS)}
_LAST_COLUMN = len(COLUMNS) - 1

# Filter modes for the "Show" drop-down.
FILTER_ALL = "all"
FILTER_MISSING_REQUIRED = "missing_required"
FILTER_MISSING_ALBUM = "missing_album"
FILTER_GUESSED = "guessed"
FILTER_DUPLICATES = "duplicates"
FILTER_ERRORS = "errors"

_BRUSH_MISSING = QBrush(QColor(245, 158, 11, 80))  # amber
_BRUSH_DUPLICATE = QBrush(QColor(99, 102, 241, 55))  # indigo
_BRUSH_ERROR = QBrush(QColor(239, 68, 68, 70))  # red


@dataclass
class LibraryStats:
    total: int = 0
    missing_required: int = 0  # no title or no artist
    missing_album: int = 0
    guessed: int = 0
    duplicate_copies: int = 0  # extra copies beyond the first of each group
    errors: int = 0


def _normalize_field(key: str, value: object) -> str:
    text = clean_text(value)
    if key == "isrc":
        return normalize_isrc(text) or text.upper()
    if key in ("year", "track_number"):
        match = re.search(r"\d+", text)
        return match.group(0) if match else ""
    return text


def _runs(sorted_rows: Sequence[int]) -> list[tuple[int, int]]:
    """Group sorted row numbers into inclusive (start, end) runs."""
    runs: list[tuple[int, int]] = []
    for row in sorted_rows:
        if runs and row == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], row)
        else:
            runs.append((row, row))
    return runs


class TrackTableModel(QAbstractTableModel):
    """All scanned tracks, editable in place."""

    changed = Signal()  # emitted after any change to the rows or their content

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tracks: list[Track] = []
        self._dup_counts: Counter[tuple] = Counter()
        self._paths: set[str] = set()
        self._italic: QFont | None = None

    # ------------------------------------------------------------ basic Qt API
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._tracks)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(COLUMNS):
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[section].title
            if role == Qt.ItemDataRole.TextAlignmentRole and COLUMNS[section].numeric:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if COLUMNS[index.column()].editable:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        track = self._tracks[index.row()]
        column = COLUMNS[index.column()]
        key = column.key

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return self._display_value(track, key)
        if role == SORT_ROLE:
            return self._sort_value(track, key)
        if role == Qt.ItemDataRole.BackgroundRole:
            if key in ("title", "artist") and not getattr(track, key):
                return _BRUSH_MISSING
            if key == "status" and track.error:
                return _BRUSH_ERROR
            if self.is_duplicate(track):
                return _BRUSH_DUPLICATE
            return None
        if role == Qt.ItemDataRole.FontRole:
            if key in track.guessed:
                if self._italic is None:
                    self._italic = QFont(QApplication.font())
                    self._italic.setItalic(True)
                return self._italic
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column.numeric:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(track, key)
        return None

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        column = COLUMNS[index.column()]
        if not column.editable:
            return False
        track = self._tracks[index.row()]
        new_value = _normalize_field(column.key, value)
        if new_value == getattr(track, column.key):
            return False
        affected = self._apply_change(track, column.key, new_value)
        self._emit_row(index.row())
        self._notify_keys(affected, skip_row=index.row())
        self.changed.emit()
        return True

    # ------------------------------------------------------------- display help
    @staticmethod
    def issues(track: Track, is_duplicate: bool) -> list[str]:
        """Short labels describing what needs attention for *track*."""
        labels: list[str] = []
        if track.error:
            labels.append("Unreadable tags")
        if not track.title and not track.artist:
            labels.append("No title or artist")
        elif not track.title:
            labels.append("No title")
        elif not track.artist:
            labels.append("No artist")
        if track.guessed:
            labels.append("Guessed: " + ", ".join(sorted(k.replace("_", " ") for k in track.guessed)))
        if is_duplicate:
            labels.append("Duplicate")
        return labels

    def _display_value(self, track: Track, key: str) -> str:
        if key == "duration":
            return format_duration(track.duration)
        if key == "status":
            return " · ".join(self.issues(track, self.is_duplicate(track))) or "OK"
        return getattr(track, key)

    @staticmethod
    def _sort_value(track: Track, key: str):
        if key == "duration":
            return track.duration
        if key in ("track_number", "year"):
            value = getattr(track, key)
            return int(value) if value.isdigit() else 0
        if key == "status":
            return len(TrackTableModel.issues(track, False))
        return str(getattr(track, key)).casefold()

    def _tooltip(self, track: Track, key: str) -> str | None:
        if key == "path":
            return track.path
        if key in ("title", "artist") and not getattr(track, key):
            return "Missing. TuneMyMusic needs a title and an artist to match this track.\nDouble-click to fill it in."
        if key in track.guessed:
            return "Guessed from the file name (or artist tags), not from the track's own tags.\nDouble-click to correct it."
        if key == "status":
            lines = self.issues(track, self.is_duplicate(track))
            if track.error:
                lines.append(track.error)
            lines.append(f"Quality: {describe_quality(track)}")
            return "\n".join(lines)
        return None

    # ------------------------------------------------------------ data access
    def tracks(self) -> list[Track]:
        """The live list of tracks (do not modify it directly)."""
        return self._tracks

    def track_at(self, row: int) -> Track:
        return self._tracks[row]

    def known_paths(self) -> set[str]:
        return set(self._paths)

    def is_duplicate(self, track: Track) -> bool:
        key = track.duplicate_key()
        return key is not None and self._dup_counts[key] > 1

    def stats(self) -> LibraryStats:
        s = LibraryStats(total=len(self._tracks))
        for track in self._tracks:
            if not track.has_required_fields:
                s.missing_required += 1
            if not track.album:
                s.missing_album += 1
            if track.guessed:
                s.guessed += 1
            if track.error:
                s.errors += 1
        s.duplicate_copies = sum(c - 1 for c in self._dup_counts.values() if c > 1)
        return s

    # ---------------------------------------------------------------- mutation
    def add_tracks(self, tracks: Sequence[Track]) -> None:
        if not tracks:
            return
        first = len(self._tracks)
        self.beginInsertRows(QModelIndex(), first, first + len(tracks) - 1)
        self._tracks.extend(tracks)
        self.endInsertRows()
        for track in tracks:
            self._count(track, +1)
            self._paths.add(path_key(track.path))
        self.changed.emit()

    def remove_rows(self, rows: Iterable[int]) -> list[Track]:
        """Remove the given source rows. Returns the removed tracks (for undo)."""
        ordered = sorted({r for r in rows if 0 <= r < len(self._tracks)})
        if not ordered:
            return []
        removed = [self._tracks[r] for r in ordered]
        runs = _runs(ordered)
        if len(runs) > 100:  # heavily fragmented: one reset is cheaper than many removals
            doomed = set(ordered)
            self.beginResetModel()
            self._tracks = [t for i, t in enumerate(self._tracks) if i not in doomed]
            self.endResetModel()
        else:
            for start, end in reversed(runs):
                self.beginRemoveRows(QModelIndex(), start, end)
                del self._tracks[start : end + 1]
                self.endRemoveRows()
        keys = set()
        for track in removed:
            self._count(track, -1)
            self._paths.discard(path_key(track.path))
            key = track.duplicate_key()
            if key:
                keys.add(key)
        self._notify_keys(keys)
        self.changed.emit()
        return removed

    def remove_tracks(self, tracks: Iterable[Track]) -> list[Track]:
        uids = {t.uid for t in tracks}
        return self.remove_rows(i for i, t in enumerate(self._tracks) if t.uid in uids)

    def clear(self) -> list[Track]:
        return self.remove_rows(range(len(self._tracks)))

    def refresh_all(self) -> None:
        """Repaint everything (e.g. after a scan, when earlier rows may have gained duplicates)."""
        if self._tracks:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._tracks) - 1, _LAST_COLUMN))
        self.changed.emit()

    def set_field(self, rows: Iterable[int], key: str, value: str, only_if_empty: bool = False) -> int:
        """Set *key* to *value* on many rows at once. Returns how many rows changed."""
        value = _normalize_field(key, value)
        changed = 0
        affected: set[tuple] = set()
        for row in set(rows):
            track = self._tracks[row]
            if getattr(track, key) == value or (only_if_empty and getattr(track, key)):
                continue
            affected |= self._apply_change(track, key, value)
            changed += 1
        self._finish_bulk_edit(changed, affected)
        return changed

    def swap_title_artist(self, rows: Iterable[int]) -> int:
        """Swap title and artist (fixes "Title - Artist" file names). Returns rows changed."""
        changed = 0
        affected: set[tuple] = set()
        for row in set(rows):
            track = self._tracks[row]
            title, artist = track.title, track.artist
            if title == artist:
                continue
            affected |= self._apply_change(track, "title", artist)
            affected |= self._apply_change(track, "artist", title)
            changed += 1
        self._finish_bulk_edit(changed, affected)
        return changed

    # ---------------------------------------------------------------- internals
    def _count(self, track: Track, delta: int) -> None:
        key = track.duplicate_key()
        if key is None:
            return
        self._dup_counts[key] += delta
        if self._dup_counts[key] <= 0:
            del self._dup_counts[key]

    def _apply_change(self, track: Track, key: str, value: str) -> set[tuple]:
        """Change one field; returns duplicate keys whose rows may need repainting."""
        affected: set[tuple] = set()
        if key in ("title", "artist"):
            old_key = track.duplicate_key()
            self._count(track, -1)
            setattr(track, key, value)
            track.reset_cache()
            self._count(track, +1)
            new_key = track.duplicate_key()
            affected = {k for k in (old_key, new_key) if k}
        else:
            setattr(track, key, value)
        track.guessed.discard(key)  # the user has now reviewed this value
        return affected

    def _emit_row(self, row: int) -> None:
        self.dataChanged.emit(self.index(row, 0), self.index(row, _LAST_COLUMN))

    def _notify_keys(self, keys: set[tuple], skip_row: int = -1) -> None:
        """Repaint every row whose duplicate status may have changed."""
        if not keys:
            return
        for row, track in enumerate(self._tracks):
            if row != skip_row and track.duplicate_key() in keys:
                self._emit_row(row)

    def _finish_bulk_edit(self, changed: int, affected: set[tuple]) -> None:
        if changed:
            self.refresh_all()  # emits `changed`


class TrackFilterProxy(QSortFilterProxyModel):
    """Search box + "Show" filter on top of :class:`TrackTableModel`."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSortRole(SORT_ROLE)
        self._text = ""
        self._mode = FILTER_ALL

    def _refilter(self, apply_change) -> None:
        """Apply a filter change using whichever API this Qt version offers.

        Qt 6.9+ wants beginFilterChange()/endFilterChange() (and deprecates
        invalidateFilter()); older versions only have invalidateFilter().
        """
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            apply_change()
            self.endFilterChange()
        else:
            apply_change()
            self.invalidateFilter()

    def set_search_text(self, text: str) -> None:
        def apply() -> None:
            self._text = text.casefold().strip()

        self._refilter(apply)

    def set_mode(self, mode: str) -> None:
        def apply() -> None:
            self._mode = mode

        self._refilter(apply)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model: TrackTableModel = self.sourceModel()  # type: ignore[assignment]
        track = model.track_at(source_row)

        mode = self._mode
        if mode == FILTER_MISSING_REQUIRED and track.has_required_fields:
            return False
        if mode == FILTER_MISSING_ALBUM and track.album:
            return False
        if mode == FILTER_GUESSED and not track.guessed:
            return False
        if mode == FILTER_DUPLICATES and not model.is_duplicate(track):
            return False
        if mode == FILTER_ERRORS and not track.error:
            return False

        if self._text:
            haystack = f"{track.title}\n{track.artist}\n{track.album}\n{track.path}".casefold()
            return all(word in haystack for word in self._text.split())
        return True
