"""Shared fixtures. Real audio files are generated with ffmpeg when it is installed."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")

_SOURCE = ["-f", "lavfi", "-i", "sine=frequency=440:duration=1"]


def make_audio(path: Path, *args: str) -> Path:
    """Create a 1-second tone at *path*. ffmpeg options must precede the output name."""
    subprocess.run(
        [FFMPEG, "-loglevel", "error", "-y", *_SOURCE, *args, str(path)],
        check=True,
    )
    return path


@pytest.fixture(scope="session")
def audio_dir(tmp_path_factory) -> Path:
    """A folder with one tagged file in every supported format."""
    if FFMPEG is None:
        pytest.skip("ffmpeg not installed")
    d = tmp_path_factory.mktemp("audio")
    meta = lambda **kw: [x for k, v in kw.items() for x in ("-metadata", f"{k}={v}")]  # noqa: E731
    make_audio(d / "t.mp3", *meta(title="MP3 Title", artist="MP3 Artist", album="MP3 Album",
                                  album_artist="MP3 AA", track="3/12", date="2019-05-01",
                                  genre="Rock", TSRC="USRC17607839"))
    make_audio(d / "t.flac", *meta(title="FLAC Title", artist="FLAC Artist", album="FLAC Album",
                                   track="5", date="2020", ISRC="GBAYE0601498"))
    make_audio(d / "t.m4a", "-c:a", "aac", *meta(title="M4A Title", artist="M4A Artist",
                                                  album="M4A Album", track="7/10", date="2018"))
    make_audio(d / "t.wav", *meta(title="WAV Title", artist="WAV Artist", album="WAV Album"))
    make_audio(d / "t.ogg", "-c:a", "libvorbis", *meta(title="OGG Title", artist="OGG Artist"))
    make_audio(d / "t.opus", "-c:a", "libopus", *meta(title="OPUS Title", artist="OPUS Artist"))
    make_audio(d / "t.aac", "-c:a", "aac", "-f", "adts", "-write_id3v2", "1",
               *meta(title="AAC Title", artist="AAC Artist", album="AAC Album"))
    return d
