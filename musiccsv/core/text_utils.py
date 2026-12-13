"""Small text helpers used throughout the app."""

from __future__ import annotations

import re
import unicodedata

# Control characters (including tabs/newlines) become spaces.
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
# Invisible characters that sometimes sneak into tags: zero-width space/joiners, BOM.
_INVISIBLE_RE = re.compile(r"[\u200b-\u200d\u2060\ufeff]")
_SPACE_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[\W_]+", re.UNICODE)
_ISRC_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")


def clean_text(value: object) -> str:
    """Return *value* as tidy single-line text.

    Handles ``None``, bytes, control characters, odd unicode forms and
    runs of whitespace, so the result is always safe to show or write to CSV.
    """
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = str(value)
    text = _INVISIBLE_RE.sub("", text)
    text = _CONTROL_RE.sub(" ", text)
    text = unicodedata.normalize("NFC", text)
    return _SPACE_RE.sub(" ", text).strip()


def normalize_key(value: object) -> str:
    """Return a loose comparison key: case, accents, spacing and punctuation ignored.

    ``"Beyoncé - Halo!"`` and ``"beyonce  halo"`` produce the same key, which is
    what we want when looking for duplicates.
    """
    text = clean_text(value).casefold().replace("&", " and ")
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    key = _NON_ALNUM_RE.sub("", stripped)
    # Titles made only of symbols (e.g. "!!!") would otherwise become empty.
    return key or text


def normalize_isrc(value: object) -> str:
    """Return a valid, upper-case ISRC (``USRC17607839``) or an empty string."""
    text = re.sub(r"[^A-Za-z0-9]", "", clean_text(value)).upper()
    return text if _ISRC_RE.match(text) else ""
