"""Guess missing metadata from file names and folder names.

This is only used when a file's tags are empty. Every value produced here is a
*guess*: the GUI marks such cells in italics so people can review them.

File-name parsing is always available. Folder-name guessing is **opt-in**
(``use_folders=True``) because arbitrary folder names ("Downloads/Misc/Old")
would otherwise produce wrong artists.

Supported file name styles (extension already removed)::

    Artist - Title
    01 - Artist - Title          01. Artist - Title      01) Title
    1-05 Artist - Title          (disc-track numbers)
    Artist_-_Title               Artist_Title_With_Underscores
    Artist - Title (Official Video)    (junk suffixes are dropped)

and, only when ``use_folders=True`` and the artist is still unknown, folder layouts such as::

    .../Artist/Album/01 Title.mp3
    .../Artist - Album/01 Title.mp3
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .text_utils import clean_text, normalize_key

# " - ", " – " or " — " with spaces on both sides. A bare hyphen ("Jay-Z") is
# never treated as a separator.
_SPACED_DASH = re.compile(r"\s+[-–—]\s+")

# Leading track numbers. Each pattern captures the track number in group 1.
# They are deliberately conservative so titles such as "7 Rings", "21 Guns",
# "99 Problems" or "1-800-273-8255" are left alone.
_LEADING_NUMBER_PATTERNS = (
    # "1-05 Title", "2.07 - Title"  (disc-track)
    re.compile(r"^\d{1,2}[-.](\d{2})(?:\s*[-._)\]]\s*|\s+)(?=\S)"),
    # "01 - Title", "7 – Title"
    re.compile(r"^(\d{1,3})\s+[-–—]\s+(?=\S)"),
    # "01. Title", "01) Title", "01-Title", "01_Title"
    re.compile(r"^(\d{2,3})\s*[-_.)\]]\s*(?=\D)"),
    # "1. Title", "1) Title"
    re.compile(r"^(\d)\s*[.)\]]\s*(?=\D)"),
    # "01 Title" (zero-padded only, so "7 Rings" survives)
    re.compile(r"^(0\d{1,2})\s+(?=\D)"),
)

# "(Official Video)", "[Lyrics]", "(HD)", "[Official Audio]" ... at the end.
_JUNK_SUFFIX = re.compile(
    r"\s*[(\[]\s*"
    r"(?:official\s+)?(?:music\s+)?"
    r"(?:video|audio|lyrics?(?:\s+video)?|visuali[sz]er|hd|hq|4k|mv|m/v)"
    r"\s*[)\]]\s*$",
    re.IGNORECASE,
)

_DISC_FOLDER = re.compile(r"^(?:cd|disc|disk)\s*\d+$", re.IGNORECASE)

# Folder names that are almost certainly *not* an artist or album.
_GENERIC_FOLDERS = frozenset(
    {
        "music", "my music", "the music", "songs", "song", "tracks", "audio",
        "downloads", "download", "desktop", "documents", "home", "users", "user",
        "itunes", "itunes media", "itunes music", "music library", "library",
        "mp3", "mp3s", "flac", "wav", "aac", "ogg", "m4a", "lossless",
        "new folder", "unknown", "unknown artist", "unknown album", "untitled",
        "various artists", "various", "compilations", "compilation", "va",
        "volumes", "mnt", "media", "storage", "sdcard", "emulated", "0", "tmp", "temp",
    }
)


@dataclass(frozen=True)
class ParsedName:
    """The result of parsing a file name."""

    title: str = ""
    artist: str = ""
    track_number: str = ""


def _strip_track_number(text: str) -> tuple[str, str]:
    """Remove a leading track number. Returns ``(rest, track_number)``."""
    for pattern in _LEADING_NUMBER_PATTERNS:
        match = pattern.match(text)
        if match:
            rest = text[match.end():].strip()
            # Never strip when nothing meaningful would be left ("01", "123 456").
            if rest and not rest.replace(" ", "").isdigit():
                return rest, str(int(match.group(1)))
    return text, ""


def _strip_junk_suffix(text: str) -> str:
    for _ in range(3):
        new = _JUNK_SUFFIX.sub("", text)
        if new == text:
            break
        text = new
    return text.strip()


def parse_stem(stem: str) -> ParsedName:
    """Parse a file name *without* its extension into title / artist / track number."""
    text = stem
    # "Artist_-_Title" (scene style) and "Artist_Title" (no spaces at all)
    if "_-_" in text:
        text = text.replace("_-_", " - ").replace("_", " ")
    elif " " not in text:
        text = text.replace("_", " ")
    text = clean_text(text)
    if not text:
        return ParsedName()

    text, track_number = _strip_track_number(text)
    parts = [p.strip() for p in _SPACED_DASH.split(text) if p.strip()]
    if not parts:
        return ParsedName(track_number=track_number)

    if len(parts) >= 2:
        artist = parts[0]
        # Keep any further " - " inside the title: "Song - Remastered 2011".
        title = " - ".join(parts[1:])
    else:
        artist, title = "", parts[0]

    return ParsedName(
        title=_strip_junk_suffix(title),
        artist=artist,
        track_number=track_number,
    )


# --------------------------------------------------------------------- folders
def _is_generic_folder(name: str) -> bool:
    key = name.casefold().strip()
    if not key or key in _GENERIC_FOLDERS or len(key) < 2:
        return True
    if key.endswith((":", "\\", "/")):  # drive roots such as "C:"
        return True
    try:
        if key == Path.home().name.casefold():
            return True
    except (RuntimeError, OSError):  # home directory cannot be determined
        pass
    return False


def _folders_nearest_first(path: str) -> list[str]:
    """Folder names above *path*, nearest first, with "CD 1"-style folders removed."""
    names = [p for p in reversed(Path(path).parent.parts) if p not in ("/", "\\")]
    return [n for n in names if not _DISC_FOLDER.match(n.strip())]


def _guess_from_folders(path: str, artist: str, album: str) -> dict[str, str]:
    """Use ``Artist/Album/file`` or ``Artist - Album/file`` layouts."""
    folders = _folders_nearest_first(path)
    if not folders:
        return {}
    album_dir = folders[0]
    artist_dir = folders[1] if len(folders) > 1 else ""
    if _is_generic_folder(album_dir):
        return {}

    result: dict[str, str] = {}
    pieces = [p.strip() for p in _SPACED_DASH.split(album_dir) if p.strip()]

    # "Pink Floyd - The Wall/01 Time.mp3"
    if len(pieces) == 2 and (not artist or normalize_key(pieces[0]) == normalize_key(artist)):
        if not artist:
            result["artist"] = pieces[0]
        if not album:
            result["album"] = pieces[1]
        return result

    # "Pink Floyd/The Wall/01 Time.mp3"
    if artist_dir and not _is_generic_folder(artist_dir):
        if not artist:
            result["artist"] = artist_dir
            if not album:
                result["album"] = album_dir
        elif not album and normalize_key(artist_dir) == normalize_key(artist):
            result["album"] = album_dir
    return result


def guess_missing(
    path: str, title: str = "", artist: str = "", album: str = "", *, use_folders: bool = False
) -> dict[str, str]:
    """Return guesses for whichever of title / artist / album are empty.

    Only keys for *empty* inputs are returned, so callers can apply the result
    blindly. Nothing is returned for fields we cannot guess with reasonable
    confidence. Folder names are only consulted when *use_folders* is True.
    """
    guesses: dict[str, str] = {}
    parsed = parse_stem(Path(path).stem)

    if not title:
        if parsed.title:
            guesses["title"] = parsed.title
        if not artist and parsed.artist:
            guesses["artist"] = parsed.artist
    elif not artist and parsed.artist:
        # The tags already have a title. Only trust the artist from the file
        # name if the file name's title agrees with it; otherwise "Disc 1 - Intro"
        # style names would produce nonsense artists.
        tag_key, name_key = normalize_key(title), normalize_key(parsed.title)
        if tag_key and name_key and (tag_key == name_key or tag_key in name_key or name_key in tag_key):
            guesses["artist"] = parsed.artist

    known_artist = artist or guesses.get("artist", "")
    known_album = album or guesses.get("album", "")
    if use_folders and (not known_artist or not known_album):
        for key, value in _guess_from_folders(path, known_artist, known_album).items():
            if key == "artist" and not artist and "artist" not in guesses:
                guesses["artist"] = value
            elif key == "album" and not album:
                guesses["album"] = value

    return {k: v for k, v in guesses.items() if v}
