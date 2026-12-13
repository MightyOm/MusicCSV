"""The data model shared by the scanner, the GUI and the exporter."""

from __future__ import annotations

import itertools
import os
from dataclasses import dataclass, field

from .text_utils import normalize_key

_uid_counter = itertools.count(1)

# Fields the user may edit in the table.
EDITABLE_FIELDS = (
    "title",
    "artist",
    "album",
    "album_artist",
    "track_number",
    "year",
    "genre",
    "isrc",
)


@dataclass(slots=True, eq=False)
class Track:
    """One audio file and the metadata we know about it.

    ``guessed`` records which fields were *not* read from the file's tags but
    derived from its file name, folder name or album-artist tag, so the GUI can
    flag them for review.
    """

    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    track_number: str = ""
    year: str = ""
    genre: str = ""
    isrc: str = ""
    duration: float = 0.0  # seconds
    bitrate: int = 0  # bits per second
    audio_format: str = ""  # "MP3", "FLAC", ...
    lossless: bool = False
    size: int = 0  # bytes
    guessed: set[str] = field(default_factory=set)
    error: str = ""
    uid: int = field(default_factory=lambda: next(_uid_counter))
    _dup_key: tuple | None = field(default=None, repr=False)

    # ------------------------------------------------------------------ helpers
    @property
    def filename(self) -> str:
        return os.path.basename(self.path)

    @property
    def has_required_fields(self) -> bool:
        """TuneMyMusic needs at least a track name and an artist to find a match."""
        return bool(self.title and self.artist)

    @property
    def quality_score(self) -> tuple[int, int, int]:
        """Sortable quality estimate: lossless first, then bitrate, then file size."""
        return (1 if self.lossless else 0, self.bitrate, self.size)

    def duplicate_key(self) -> tuple[str, str] | None:
        """Normalised (title, artist) used to spot duplicates; ``None`` if incomplete.

        The result is cached. Call :meth:`reset_cache` after changing the title
        or artist.
        """
        if self._dup_key is None:
            title = normalize_key(self.title)
            artist = normalize_key(self.artist)
            self._dup_key = (title, artist) if title and artist else ()
        return self._dup_key or None

    def reset_cache(self) -> None:
        self._dup_key = None


def format_duration(seconds: float) -> str:
    """``187.4`` -> ``'3:07'``; ``3725`` -> ``'1:02:05'``; unknown -> ``''``."""
    if not seconds or seconds < 0:
        return ""
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def describe_quality(track: Track) -> str:
    """Short human-readable quality label, e.g. ``'FLAC · lossless'`` or ``'MP3 · 320 kbps'``."""
    fmt = track.audio_format or "?"
    if track.lossless:
        return f"{fmt} · lossless"
    if track.bitrate:
        return f"{fmt} · {round(track.bitrate / 1000)} kbps"
    return fmt
