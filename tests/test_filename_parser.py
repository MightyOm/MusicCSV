import pytest

from musiccsv.core.filename_parser import guess_missing, parse_stem


@pytest.mark.parametrize(
    "stem, artist, title, track",
    [
        ("Daft Punk - One More Time", "Daft Punk", "One More Time", ""),
        ("01 - Daft Punk - One More Time", "Daft Punk", "One More Time", "1"),
        ("01. Daft Punk - One More Time", "Daft Punk", "One More Time", "1"),
        ("01) Daft Punk - One More Time", "Daft Punk", "One More Time", "1"),
        ("1-05 Daft Punk - One More Time", "Daft Punk", "One More Time", "5"),
        ("07 Karma Police", "", "Karma Police", "7"),
        ("12-Karma Police", "", "Karma Police", "12"),
        ("Daft_Punk_-_One_More_Time", "Daft Punk", "One More Time", ""),
        ("Daft_Punk_One_More_Time", "", "Daft Punk One More Time", ""),
        ("Jay-Z - 99 Problems", "Jay-Z", "99 Problems", ""),
        ("Artist - Song - Remastered 2011", "Artist", "Song - Remastered 2011", ""),
        ("Radiohead – Creep", "Radiohead", "Creep", ""),  # en dash
        ("Artist - Title (Official Video)", "Artist", "Title", ""),
        ("Artist - Title [Official Music Video]", "Artist", "Title", ""),
        ("Artist - Title (Lyrics) [HD]", "Artist", "Title", ""),
        ("Artist - Title (Live)", "Artist", "Title (Live)", ""),  # real info is kept
    ],
)
def test_parse_stem(stem, artist, title, track):
    parsed = parse_stem(stem)
    assert (parsed.artist, parsed.title, parsed.track_number) == (artist, title, track)


@pytest.mark.parametrize(
    "stem",
    ["7 Rings", "21 Guns", "99 Problems", "1-800-273-8255", "10.000 Hours", "2 Become 1", "1999", "01"],
)
def test_titles_starting_with_numbers_are_preserved(stem):
    parsed = parse_stem(stem)
    assert parsed.title == stem
    assert parsed.artist == ""


def test_empty_stem():
    assert parse_stem("") == parse_stem("   ")
    assert parse_stem("").title == ""


class TestGuessMissing:
    def test_title_and_artist_from_filename(self):
        g = guess_missing("/x/Daft Punk - One More Time.mp3")
        assert g == {"title": "One More Time", "artist": "Daft Punk"}

    def test_only_empty_fields_are_returned(self):
        g = guess_missing("/x/Daft Punk - One More Time.mp3", title="One More Time", artist="Daft Punk", album="A")
        assert g == {}

    def test_artist_from_filename_when_title_tag_matches(self):
        g = guess_missing("/x/Daft Punk - One More Time.mp3", title="One More Time")
        assert g == {"artist": "Daft Punk"}

    def test_artist_not_taken_from_filename_when_title_disagrees(self):
        g = guess_missing("/x/Disc 1 - Something Else.mp3", title="Intro")
        assert "artist" not in g

    def test_artist_album_folder_layout(self):
        g = guess_missing("/music/Pink Floyd/The Wall/01 Time.mp3", use_folders=True)
        assert g == {"title": "Time", "artist": "Pink Floyd", "album": "The Wall"}

    def test_artist_dash_album_folder(self):
        g = guess_missing("/x/Pink Floyd - The Wall/01 Time.mp3", use_folders=True)
        assert g["artist"] == "Pink Floyd" and g["album"] == "The Wall"

    def test_disc_folders_are_skipped(self):
        g = guess_missing("/music/Pink Floyd/The Wall/CD 1/01 Time.mp3", use_folders=True)
        assert g["artist"] == "Pink Floyd" and g["album"] == "The Wall"

    def test_album_guessed_when_artist_known_and_matches_folder(self):
        g = guess_missing("/music/Pink Floyd/The Wall/Time.mp3", title="Time", artist="Pink Floyd", use_folders=True)
        assert g == {"album": "The Wall"}

    def test_generic_folders_are_ignored(self):
        assert "artist" not in guess_missing("/home/bob/Music/Downloads/song.mp3", use_folders=True)
        assert "album" not in guess_missing("/home/bob/Music/song.mp3", use_folders=True)

    def test_title_falls_back_to_filename(self):
        assert guess_missing("/x/whatever.mp3") == {"title": "whatever"}

    def test_folders_are_ignored_unless_requested(self):
        assert guess_missing("/music/Pink Floyd/The Wall/01 Time.mp3") == {"title": "Time"}
        assert guess_missing("/music/Misc Stuff/Old/song.mp3") == {"title": "song"}
