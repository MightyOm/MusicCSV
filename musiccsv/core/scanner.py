"""Find audio files on disk and read their tags in batches.

Two steps, both free of any GUI code:

1. :func:`discover_audio_files` walks files/folders and returns the audio paths.
2. :func:`read_tracks_in_batches` reads tags in a thread pool and yields lists
   of :class:`~musiccsv.core.models.Track`, so a GUI can show results as they
   arrive and stay responsive even for very large libraries.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial

from .formats import is_supported
from .metadata import read_track
from .models import Track

# Folders that never contain music you want and can be huge or inaccessible.
_SKIPPED_DIR_NAMES = frozenset({"$recycle.bin", "system volume information", "@eadir", "lost+found"})


def path_key(path: str) -> str:
    """Canonical key used to recognise the same file added twice."""
    return os.path.normcase(os.path.abspath(path))


@dataclass
class DiscoveryResult:
    """Outcome of looking for audio files."""

    paths: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)  # explicitly chosen files we cannot read
    problems: list[str] = field(default_factory=list)  # folders we could not open, missing paths
    already_loaded: int = 0  # files skipped because they are already in the table


def _skip_dir(name: str) -> bool:
    return name.startswith(".") or name.casefold() in _SKIPPED_DIR_NAMES


def _skip_file(name: str) -> bool:
    # "._song.mp3" files are macOS metadata sidecars, not real audio.
    return name.startswith("._")


def discover_audio_files(
    inputs: Iterable[str],
    *,
    recursive: bool = True,
    known: set[str] | None = None,
    is_cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int], None] | None = None,
) -> DiscoveryResult:
    """Collect audio file paths from a mix of files and folders.

    Args:
        inputs: Files and/or folders chosen by the user.
        recursive: Descend into sub-folders of chosen folders.
        known: ``path_key`` values already loaded; those files are skipped.
        is_cancelled: Polled regularly; return True to stop early.
        progress: Called with the running number of files found.
    """
    result = DiscoveryResult()
    seen: set[str] = set(known) if known else set()
    already_in_table = set(known) if known else set()

    def add(path: str) -> None:
        key = path_key(path)
        if key in seen:
            if key in already_in_table:
                result.already_loaded += 1
            return
        seen.add(key)
        result.paths.append(path)
        if progress and len(result.paths) % 200 == 0:
            progress(len(result.paths))

    for item in inputs:
        if is_cancelled():
            break
        if os.path.isdir(item):
            _walk_folder(item, recursive, add, result, is_cancelled)
        elif os.path.isfile(item):
            name = os.path.basename(item)
            if _skip_file(name):
                continue
            if is_supported(item):
                add(item)
            else:
                result.unsupported.append(item)
        else:
            result.problems.append(f"Not found: {item}")

    if progress:
        progress(len(result.paths))
    return result


def _walk_folder(
    root: str,
    recursive: bool,
    add: Callable[[str], None],
    result: DiscoveryResult,
    is_cancelled: Callable[[], bool],
) -> None:
    def on_error(exc: OSError) -> None:
        result.problems.append(f"Cannot read folder {exc.filename}: {exc.strerror or exc}")

    visited: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root, onerror=on_error, followlinks=True):
        if is_cancelled():
            return
        # Guard against symlink loops.
        real = os.path.realpath(dirpath)
        if real in visited:
            dirnames[:] = []
            continue
        visited.add(real)

        dirnames[:] = sorted((d for d in dirnames if not _skip_dir(d)), key=str.casefold) if recursive else []
        for name in sorted(filenames, key=str.casefold):
            if _skip_file(name) or not is_supported(name):
                continue
            add(os.path.join(dirpath, name))


def default_worker_count() -> int:
    """Threads for tag reading. Mostly waiting on disk, so more than the CPU count helps."""
    return max(2, min(8, (os.cpu_count() or 2) * 2))


def read_tracks_in_batches(
    paths: list[str],
    *,
    guess_missing_info: bool = True,
    use_folders: bool = False,
    batch_size: int = 200,
    workers: int | None = None,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> Iterator[list[Track]]:
    """Read tags for *paths* and yield them in order, ``batch_size`` tracks at a time."""
    reader = partial(read_track, guess_missing_info=guess_missing_info, use_folders=use_folders)
    with ThreadPoolExecutor(max_workers=workers or default_worker_count()) as pool:
        for start in range(0, len(paths), batch_size):
            if is_cancelled():
                return
            yield list(pool.map(reader, paths[start : start + batch_size]))
