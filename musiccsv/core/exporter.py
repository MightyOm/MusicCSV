"""Write tracks to a CSV file that TuneMyMusic's "Upload file" source can read.

The column layout mirrors the CSV that TuneMyMusic itself produces with its
*Backup to file* feature, so it is a format TuneMyMusic is guaranteed to
understand::

    Track name,Artist name,Album,Playlist name,Type,ISRC,Spotify - id

* ``Track name`` and ``Artist name`` are what TuneMyMusic mainly matches on.
* ``Album`` and ``ISRC`` improve match accuracy when present.
* ``Playlist name`` groups rows into a playlist; ``Type`` is ``Playlist`` for a
  normal playlist and ``Favorite`` for liked songs (TuneMyMusic's own exports
  label liked songs with the playlist name ``Favorite Songs``).
* ``Spotify - id`` is left blank: local files have no Spotify id.

If TuneMyMusic ever changes its format, ``TMM_COLUMNS`` and ``_row_for`` are
the only places that need to change.
"""

from __future__ import annotations

import csv
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .models import Track
from .text_utils import clean_text, normalize_isrc

TMM_COLUMNS = (
    "Track name",
    "Artist name",
    "Album",
    "Playlist name",
    "Type",
    "ISRC",
    "Spotify - id",
)

MODE_PLAYLIST = "playlist"
MODE_FAVORITES = "favorites"

TYPE_PLAYLIST = "Playlist"
TYPE_FAVORITE = "Favorite"
FAVORITES_PLAYLIST_NAME = "Favorite Songs"
DEFAULT_PLAYLIST_NAME = "My Local Music"


class ExportError(Exception):
    """Raised with a user-friendly message when an export cannot be completed."""


@dataclass
class ExportOptions:
    mode: str = MODE_PLAYLIST
    playlist_name: str = DEFAULT_PLAYLIST_NAME
    skip_incomplete: bool = True  # drop tracks lacking a title or an artist
    skip_duplicates: bool = True  # drop repeats of the same title + artist
    max_tracks_per_file: int = 0  # 0 = a single file
    utf8_bom: bool = False  # only helpful for old versions of Excel


@dataclass
class ExportPlan:
    """What an export *would* write, without touching the disk."""

    tracks: list[Track] = field(default_factory=list)
    skipped_incomplete: list[Track] = field(default_factory=list)
    skipped_duplicates: list[Track] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.tracks)


@dataclass
class ExportResult:
    files: list[Path]
    tracks_written: int
    skipped_incomplete: int
    skipped_duplicates: int


# ---------------------------------------------------------------------- planning
def plan_export(tracks: Sequence[Track], options: ExportOptions) -> ExportPlan:
    """Decide which tracks go into the file(s), keeping the table's order."""
    plan = ExportPlan()
    seen: set[tuple] = set()
    for track in tracks:
        if options.skip_incomplete and not track.has_required_fields:
            plan.skipped_incomplete.append(track)
            continue
        if options.skip_duplicates:
            key = track.duplicate_key()
            if key is not None:
                if key in seen:
                    plan.skipped_duplicates.append(track)
                    continue
                seen.add(key)
        plan.tracks.append(track)
    return plan


# ----------------------------------------------------------------------- writing
def _playlist_label(options: ExportOptions, part: int, parts: int) -> tuple[str, str]:
    """Return ``(playlist name, type)`` for a given output file."""
    if options.mode == MODE_FAVORITES:
        return FAVORITES_PLAYLIST_NAME, TYPE_FAVORITE
    name = clean_text(options.playlist_name) or DEFAULT_PLAYLIST_NAME
    if parts > 1:
        name = f"{name} ({part} of {parts})"
    return name, TYPE_PLAYLIST


def _row_for(track: Track, playlist: str, row_type: str) -> list[str]:
    return [
        clean_text(track.title),
        clean_text(track.artist),
        clean_text(track.album),
        playlist,
        row_type,
        normalize_isrc(track.isrc),  # only valid ISRCs are written
        "",  # "Spotify - id": unknown for local files
    ]


def _output_paths(destination: Path, parts: int) -> list[Path]:
    if parts == 1:
        return [destination]
    width = max(2, len(str(parts)))
    return [
        destination.with_name(f"{destination.stem}_part{i:0{width}d}{destination.suffix}")
        for i in range(1, parts + 1)
    ]


def _write_file(path: Path, tracks: Sequence[Track], playlist: str, row_type: str, bom: bool) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        if bom:
            handle.write("\ufeff")
        writer = csv.writer(handle, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        writer.writerow(TMM_COLUMNS)
        for track in tracks:
            writer.writerow(_row_for(track, playlist, row_type))


def _verify_file(path: Path, expected_rows: int) -> None:
    """Re-read what we wrote to be sure the file is complete and well-formed."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    if not rows or tuple(rows[0]) != TMM_COLUMNS:
        raise ExportError("The exported file failed verification (header mismatch).")
    if len(rows) - 1 != expected_rows:
        raise ExportError(
            f"The exported file failed verification ({len(rows) - 1} rows written, {expected_rows} expected)."
        )
    if any(len(row) != len(TMM_COLUMNS) for row in rows):
        raise ExportError("The exported file failed verification (inconsistent columns).")


def export_csv(tracks: Sequence[Track], destination: str | os.PathLike, options: ExportOptions) -> ExportResult:
    """Write *tracks* to *destination* (or several ``_partNN`` files).

    Files are first written under a temporary name, verified, and only then
    moved into place, so a failed export never leaves a half-written CSV
    where a good one used to be.

    Raises:
        ExportError: with a message suitable for showing to the user.
    """
    destination = Path(destination)
    if destination.suffix.lower() != ".csv":
        destination = destination.with_name(destination.name + ".csv")

    plan = plan_export(tracks, options)
    if not plan.tracks:
        raise ExportError(
            "There is nothing to export. Every track was skipped "
            "(missing title/artist or duplicates), or the list is empty."
        )

    per_file = options.max_tracks_per_file if options.max_tracks_per_file > 0 else len(plan.tracks)
    parts = math.ceil(len(plan.tracks) / per_file)
    chunks = [plan.tracks[i * per_file : (i + 1) * per_file] for i in range(parts)]
    finals = _output_paths(destination, parts)
    temps = [p.with_name(p.name + ".part") for p in finals]

    try:
        for index, (chunk, temp) in enumerate(zip(chunks, temps), start=1):
            playlist, row_type = _playlist_label(options, index, parts)
            _write_file(temp, chunk, playlist, row_type, options.utf8_bom)
            _verify_file(temp, len(chunk))
        for temp, final in zip(temps, finals):
            os.replace(temp, final)
    except PermissionError as exc:
        _cleanup(temps)
        raise ExportError(
            f"Permission denied writing to '{exc.filename or destination}'.\n"
            "Choose a different folder, and close the file if it is open in another program."
        ) from exc
    except OSError as exc:
        _cleanup(temps)
        raise ExportError(f"Could not write the CSV file: {exc.strerror or exc}") from exc
    except ExportError:
        _cleanup(temps)
        raise

    return ExportResult(
        files=finals,
        tracks_written=len(plan.tracks),
        skipped_incomplete=len(plan.skipped_incomplete),
        skipped_duplicates=len(plan.skipped_duplicates),
    )


def _cleanup(paths: Sequence[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
