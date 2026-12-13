"""Which audio file types the app understands."""

from __future__ import annotations

import os

# The six formats requested, plus a few close relatives that Mutagen reads
# with exactly the same code paths (Ogg Opus / Ogg audio, AIFF).
SUPPORTED_EXTENSIONS = frozenset(
    {
        ".mp3",
        ".flac",
        ".m4a",
        ".wav",
        ".aac",
        ".ogg",
        ".oga",
        ".opus",
        ".aif",
        ".aiff",
    }
)


def is_supported(path: str) -> bool:
    """Return True if *path* has a supported audio extension (case-insensitive)."""
    return os.path.splitext(path)[1].lower() in SUPPORTED_EXTENSIONS


def file_dialog_filter() -> str:
    """Filter string for QFileDialog, e.g. ``Audio files (*.mp3 *.flac ...)``."""
    patterns = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTENSIONS))
    return f"Audio files ({patterns});;All files (*)"
