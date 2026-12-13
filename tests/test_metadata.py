import pytest

from musiccsv.core.metadata import read_track
from tests.conftest import make_audio, needs_ffmpeg

pytestmark = needs_ffmpeg


def read(audio_dir, name, **kw):
    return read_track(str(audio_dir / name), **kw)


def test_mp3_full_tags(audio_dir):
    t = read(audio_dir, "t.mp3")
    assert (t.title, t.artist, t.album, t.album_artist) == ("MP3 Title", "MP3 Artist", "MP3 Album", "MP3 AA")
    assert (t.track_number, t.year, t.genre, t.isrc) == ("3", "2019", "Rock", "USRC17607839")
    assert t.audio_format == "MP3" and not t.lossless and t.duration == pytest.approx(1.0, abs=0.2)
    assert t.guessed == set() and t.error == ""


def test_flac(audio_dir):
    t = read(audio_dir, "t.flac")
    assert (t.title, t.artist, t.album, t.track_number, t.year, t.isrc) == (
        "FLAC Title", "FLAC Artist", "FLAC Album", "5", "2020", "GBAYE0601498")
    assert t.lossless


def test_m4a(audio_dir):
    t = read(audio_dir, "t.m4a")
    assert (t.title, t.artist, t.album, t.track_number, t.year) == ("M4A Title", "M4A Artist", "M4A Album", "7", "2018")
    assert not t.lossless


def test_wav_riff_info_tags(audio_dir):
    t = read(audio_dir, "t.wav")
    assert (t.title, t.artist, t.album) == ("WAV Title", "WAV Artist", "WAV Album")
    assert t.lossless


def test_wav_with_id3_chunk(tmp_path):
    from mutagen.id3 import TALB, TIT2, TPE1
    from mutagen.wave import WAVE

    p = make_audio(tmp_path / "id3.wav")
    wav = WAVE(str(p))
    wav.add_tags()
    wav.tags.add(TIT2(encoding=3, text="Chunk Title"))
    wav.tags.add(TPE1(encoding=3, text="Chunk Artist"))
    wav.tags.add(TALB(encoding=3, text="Chunk Album"))
    wav.save()
    t = read_track(str(p))
    assert (t.title, t.artist, t.album) == ("Chunk Title", "Chunk Artist", "Chunk Album")


def test_ogg_and_opus(audio_dir):
    assert (read(audio_dir, "t.ogg").title, read(audio_dir, "t.ogg").artist) == ("OGG Title", "OGG Artist")
    assert (read(audio_dir, "t.opus").title, read(audio_dir, "t.opus").artist) == ("OPUS Title", "OPUS Artist")
    assert read(audio_dir, "t.opus").bitrate > 0  # estimated when the format does not report one


def test_aac_with_id3_header(audio_dir):
    t = read(audio_dir, "t.aac")
    assert (t.title, t.artist, t.album) == ("AAC Title", "AAC Artist", "AAC Album")
    assert t.error == ""


def test_untagged_files_fall_back_to_filename(tmp_path):
    p = make_audio(tmp_path / "Daft Punk - One More Time.mp3")
    t = read_track(str(p))
    assert (t.title, t.artist) == ("One More Time", "Daft Punk")
    assert t.guessed == {"title", "artist"}


def test_guessing_can_be_disabled(tmp_path):
    p = make_audio(tmp_path / "Daft Punk - One More Time.mp3")
    t = read_track(str(p), guess_missing_info=False)
    assert (t.title, t.artist, t.guessed) == ("", "", set())


def test_album_artist_is_used_when_artist_is_missing(tmp_path):
    p = make_audio(tmp_path / "x.mp3", "-metadata", "title=Song", "-metadata", "album_artist=The Band")
    t = read_track(str(p))
    assert t.artist == "The Band" and "artist" in t.guessed


def test_various_artists_is_not_used_as_artist(tmp_path):
    p = make_audio(tmp_path / "x.mp3", "-metadata", "title=Song", "-metadata", "album_artist=Various Artists")
    assert read_track(str(p)).artist == ""


def test_corrupt_file_does_not_raise(tmp_path):
    p = tmp_path / "Band - Broken.mp3"
    p.write_bytes(b"\x00\x01garbage" * 100)
    t = read_track(str(p))
    assert t.error
    assert (t.title, t.artist) == ("Broken", "Band")  # still usable via the file name


def test_empty_and_missing_files_do_not_raise(tmp_path):
    empty = tmp_path / "empty.flac"
    empty.write_bytes(b"")
    assert read_track(str(empty)).error
    missing = read_track(str(tmp_path / "gone.mp3"))
    assert "Cannot access" in missing.error


def test_truncated_file_is_handled(audio_dir, tmp_path):
    data = (audio_dir / "t.flac").read_bytes()[:200]
    p = tmp_path / "cut.flac"
    p.write_bytes(data)
    read_track(str(p))  # must simply not raise


def test_folder_guessing_is_opt_in(tmp_path):
    folder = tmp_path / "Pink Floyd" / "The Wall"
    folder.mkdir(parents=True)
    p = make_audio(folder / "01 Time.mp3")
    off = read_track(str(p))
    on = read_track(str(p), use_folders=True)
    assert (off.title, off.artist, off.album) == ("Time", "", "")
    assert (on.title, on.artist, on.album) == ("Time", "Pink Floyd", "The Wall")
    assert on.guessed == {"title", "artist", "album"}
