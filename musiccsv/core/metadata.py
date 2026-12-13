"""Read audio metadata with Mutagen.

:func:`read_track` is the only function other modules need. It **never
raises**: a damaged or unreadable file simply produces a ``Track`` whose
``error`` field explains what went wrong, so one bad file can never abort a
scan of a large library.
"""

from __future__ import annotations

import os
import re
import struct

import mutagen
from mutagen.aac import AAC
from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggflac import OggFLAC
from mutagen.wave import WAVE

from .filename_parser import guess_missing
from .models import Track
from .text_utils import clean_text, normalize_isrc

_YEAR_RE = re.compile(r"(\d{4})")
_LEADING_INT_RE = re.compile(r"\s*(\d+)")
_VARIOUS_ARTISTS = {"various artists", "various", "va", "compilation"}

# Formats that may carry ID3 tags even if Mutagen did not attach them itself
# (typically raw ADTS ``.aac`` files with an ID3v2 header).
_ID3_FALLBACK_EXTENSIONS = {".aac", ".mp3", ".wav", ".aif", ".aiff"}


# --------------------------------------------------------------------- helpers
def _join(values: object) -> str:
    """Join one or many tag values into a single clean string."""
    if values is None:
        return ""
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        values = [values]
    parts = [clean_text(v) for v in values]
    return ", ".join(p for p in parts if p)


def _first_int(value: str) -> str:
    """``'03/12'`` -> ``'3'``; anything without a positive number -> ``''``."""
    match = _LEADING_INT_RE.match(value or "")
    number = int(match.group(1)) if match else 0
    return str(number) if number > 0 else ""


def _year(value: str) -> str:
    match = _YEAR_RE.search(value or "")
    return match.group(1) if match else ""


# ------------------------------------------------------- per-tag-format readers
def _from_id3(tags: ID3) -> dict[str, str]:
    def text(*frames: str) -> str:
        for name in frames:
            frame = tags.get(name)
            if frame is None:
                continue
            if name == "TCON":  # translates "(17)" style codes into genre names
                value = _join(getattr(frame, "genres", None))
            else:
                value = _join(getattr(frame, "text", None))
            if value:
                return value
        return ""

    return {
        "title": text("TIT2"),
        "artist": text("TPE1"),
        "album": text("TALB"),
        "album_artist": text("TPE2"),
        "track_number": text("TRCK"),
        "year": text("TDRC", "TYER", "TORY"),
        "genre": text("TCON"),
        "isrc": text("TSRC"),
    }


def _from_mp4(tags) -> dict[str, str]:
    def text(key: str) -> str:
        value = tags.get(key)
        return _join(value) if value else ""

    track = ""
    trkn = tags.get("trkn")
    if trkn:
        try:
            track = str(trkn[0][0] or "")
        except (IndexError, TypeError):
            track = ""

    return {
        "title": text("\xa9nam"),
        "artist": text("\xa9ART"),
        "album": text("\xa9alb"),
        "album_artist": text("aART"),
        "track_number": track,
        "year": text("\xa9day"),
        "genre": text("\xa9gen"),
        "isrc": text("----:com.apple.iTunes:ISRC"),
    }


def _from_vorbis(tags) -> dict[str, str]:
    """FLAC, Ogg Vorbis, Ogg Opus: Vorbis comments (case-insensitive keys)."""

    def text(*keys: str) -> str:
        for key in keys:
            try:
                value = tags.get(key)
            except Exception:  # exotic tag containers
                value = None
            if value:
                joined = _join(value)
                if joined:
                    return joined
        return ""

    return {
        "title": text("title"),
        "artist": text("artist", "performer"),
        "album": text("album"),
        "album_artist": text("albumartist", "album artist"),
        "track_number": text("tracknumber", "track"),
        "year": text("date", "year", "originaldate"),
        "genre": text("genre"),
        "isrc": text("isrc"),
    }


# RIFF "LIST/INFO" chunk keys -> our field names (what Windows, ffmpeg, Audacity ... write into WAV files)
_RIFF_INFO_FIELDS = {
    b"INAM": "title",
    b"IART": "artist",
    b"IPRD": "album",
    b"IAAR": "album_artist",
    b"ICRD": "year",
    b"IGNR": "genre",
    b"ITRK": "track_number",
    b"IPRT": "track_number",
}
_MAX_INFO_CHUNK = 1 << 20  # 1 MiB; real INFO chunks are a few hundred bytes


def _decode_info_text(raw: bytes) -> str:
    raw = raw.split(b"\x00", 1)[0]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def _parse_info_body(body: bytes) -> dict[str, str]:
    result: dict[str, str] = {}
    pos = 0
    while pos + 8 <= len(body):
        chunk_id = body[pos : pos + 4]
        (size,) = struct.unpack("<I", body[pos + 4 : pos + 8])
        data = body[pos + 8 : pos + 8 + size]
        key = _RIFF_INFO_FIELDS.get(chunk_id)
        if key and key not in result:
            value = _decode_info_text(data)
            if value:
                result[key] = value
        pos += 8 + size + (size & 1)
    return result


def _read_riff_info(path: str) -> dict[str, str]:
    """Read WAV tags stored in a RIFF ``LIST``/``INFO`` chunk (Mutagen cannot)."""
    with open(path, "rb") as handle:
        header = handle.read(12)
        if len(header) < 12 or header[:4] not in (b"RIFF", b"RF64") or header[8:12] != b"WAVE":
            return {}
        file_size = os.fstat(handle.fileno()).st_size
        pos = 12
        while pos + 8 <= file_size:
            handle.seek(pos)
            chunk_header = handle.read(8)
            if len(chunk_header) < 8:
                break
            chunk_id = chunk_header[:4]
            (size,) = struct.unpack("<I", chunk_header[4:])
            if chunk_id == b"LIST" and 4 <= size <= _MAX_INFO_CHUNK:
                body = handle.read(size)
                if body[:4] == b"INFO":
                    return _parse_info_body(body[4:])
            pos += 8 + size + (size & 1)
    return {}


def _open_audio(path: str, ext: str):
    """``mutagen.File`` with a fallback for ``.aac`` files it mis-detects.

    A raw ADTS stream that starts with an ID3v2 header is mistaken for an MP3.
    """
    failure: Exception | None = None
    try:
        audio = mutagen.File(path)
        if audio is not None:
            return audio
    except Exception as exc:
        failure = exc
    if ext == ".aac":
        try:
            return AAC(path)
        except Exception:
            pass
    if failure is not None:
        raise failure
    return None


def _extract_tags(audio, path: str) -> dict[str, str]:
    tags = audio.tags
    if tags is None and os.path.splitext(path)[1].lower() in _ID3_FALLBACK_EXTENSIONS:
        try:
            tags = ID3(path)
        except Exception:  # no ID3 header, or unreadable: simply no tags
            tags = None
    fields: dict[str, str] = {}
    if tags is not None:
        if isinstance(tags, ID3):
            fields = _from_id3(tags)
        elif isinstance(audio, MP4):
            fields = _from_mp4(tags)
        else:
            fields = _from_vorbis(tags)
    if isinstance(audio, WAVE) and not (fields.get("title") and fields.get("artist")):
        riff = _read_riff_info(path)
        fields = {key: fields.get(key) or riff.get(key, "") for key in {*fields, *riff}}
    return fields


def _fill_audio_info(track: Track, audio) -> None:
    info = getattr(audio, "info", None)
    if info is not None:
        track.duration = float(getattr(info, "length", 0) or 0)
        track.bitrate = int(getattr(info, "bitrate", 0) or 0)
    track.lossless = isinstance(audio, (FLAC, WAVE, AIFF, OggFLAC)) or (
        isinstance(audio, MP4) and str(getattr(info, "codec", "")).lower() == "alac"
    )
    # Some formats (Opus) do not report a bitrate; estimate it for quality ranking.
    if not track.bitrate and track.duration > 0 and track.size > 0:
        track.bitrate = int(track.size * 8 / track.duration)


# ------------------------------------------------------------------ public API
def read_track(path: str, guess_missing_info: bool = True, use_folders: bool = False) -> Track:
    """Read one audio file and return a :class:`Track`. Never raises.

    Args:
        guess_missing_info: Fill empty fields from the file name / album-artist tag.
        use_folders: Additionally guess artist/album from ``Artist/Album`` folder names.
    """
    ext = os.path.splitext(path)[1].lower()
    track = Track(path=path, audio_format=ext.lstrip(".").upper())

    try:
        fields: dict[str, str] = {}
        audio = None

        try:
            track.size = os.path.getsize(path)
        except OSError as exc:
            track.error = f"Cannot access file: {exc.strerror or exc}"

        if not track.error:
            try:
                audio = _open_audio(path, ext)
            except Exception as exc:  # Mutagen raises many different errors on damaged files
                track.error = f"Could not read tags: {exc}"
            else:
                if audio is None:
                    track.error = "Unrecognised or damaged audio file"

        if audio is not None:
            _fill_audio_info(track, audio)
            try:
                fields = _extract_tags(audio, path)
            except Exception as exc:
                track.error = f"Could not read tags: {exc}"

        track.title = clean_text(fields.get("title"))
        track.artist = clean_text(fields.get("artist"))
        track.album = clean_text(fields.get("album"))
        track.album_artist = clean_text(fields.get("album_artist"))
        track.track_number = _first_int(clean_text(fields.get("track_number")))
        track.year = _year(clean_text(fields.get("year")))
        track.genre = clean_text(fields.get("genre"))
        track.isrc = normalize_isrc(fields.get("isrc"))

        if guess_missing_info:
            _apply_guesses(track, use_folders)
    except Exception as exc:  # last-resort safety net: never abort a scan
        track.error = track.error or f"Unexpected error: {exc}"
    return track


def _apply_guesses(track: Track, use_folders: bool) -> None:
    """Fill empty fields from the album-artist tag, file name and folder names."""
    if (
        not track.artist
        and track.album_artist
        and track.album_artist.casefold() not in _VARIOUS_ARTISTS
    ):
        track.artist = track.album_artist
        track.guessed.add("artist")

    guesses = guess_missing(
        track.path,
        title=track.title,
        artist=track.artist,
        album=track.album,
        use_folders=use_folders,
    )
    for key, value in guesses.items():
        if not getattr(track, key):
            setattr(track, key, value)
            track.guessed.add(key)
