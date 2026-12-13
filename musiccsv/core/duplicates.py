"""Find groups of duplicate tracks and decide which copy to keep."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from .models import Track
from .text_utils import normalize_key

STRATEGY_QUALITY = "quality"  # keep the best-sounding copy
STRATEGY_FIRST = "first"  # keep whichever was found first
STRATEGY_NONE = "none"  # mark nothing; the user decides


def duplicate_key(track: Track, include_album: bool = False) -> tuple | None:
    """Comparison key for *track*, or ``None`` if it lacks a title or artist."""
    base = track.duplicate_key()
    if base is None:
        return None
    if include_album:
        return (*base, normalize_key(track.album))
    return base


def find_duplicate_groups(
    tracks: Iterable[Track], include_album: bool = False
) -> list[list[Track]]:
    """Return lists of tracks that share a title + artist (optionally album).

    Only groups with two or more tracks are returned. Order inside a group
    follows the order of *tracks*; groups are sorted by title/artist.
    """
    buckets: dict[tuple, list[Track]] = {}
    for track in tracks:
        key = duplicate_key(track, include_album)
        if key is not None:
            buckets.setdefault(key, []).append(track)
    groups = [group for group in buckets.values() if len(group) > 1]
    groups.sort(key=lambda g: (g[0].artist.casefold(), g[0].title.casefold()))
    return groups


def pick_keeper(group: Sequence[Track], strategy: str = STRATEGY_QUALITY) -> Track | None:
    """Choose which track of a duplicate group to keep (``None`` = no preference)."""
    if not group or strategy == STRATEGY_NONE:
        return None
    if strategy == STRATEGY_FIRST:
        return group[0]
    # max() returns the first of equally good tracks, so ties keep the earliest.
    return max(group, key=lambda t: t.quality_score)
