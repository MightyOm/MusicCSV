from musiccsv.core.duplicates import (
    STRATEGY_FIRST, STRATEGY_NONE, STRATEGY_QUALITY, find_duplicate_groups, pick_keeper,
)
from musiccsv.core.models import Track


def t(title, artist, album="", **kw):
    return Track(path=f"/m/{title}-{artist}-{album}-{kw}.mp3", title=title, artist=artist, album=album, **kw)


def test_groups_ignore_case_accents_and_punctuation():
    a, b, c = t("Halo", "Beyoncé"), t("halo!", "BEYONCE"), t("Halo", "Someone Else")
    groups = find_duplicate_groups([a, b, c])
    assert groups == [[a, b]]


def test_incomplete_tracks_are_never_duplicates():
    assert find_duplicate_groups([t("", "A"), t("", "A"), t("X", ""), t("X", "")]) == []


def test_include_album_option():
    a, b = t("Song", "Band", "Album 1"), t("Song", "Band", "Album 2")
    assert find_duplicate_groups([a, b], include_album=False) == [[a, b]]
    assert find_duplicate_groups([a, b], include_album=True) == []


def test_keeper_strategies():
    mp3 = t("S", "B", bitrate=320_000, size=10)
    flac = t("S", "B", bitrate=900_000, lossless=True, size=30)
    low = t("S", "B", bitrate=128_000, size=5)
    group = [mp3, low, flac]
    assert pick_keeper(group, STRATEGY_QUALITY) is flac
    assert pick_keeper(group, STRATEGY_FIRST) is mp3
    assert pick_keeper(group, STRATEGY_NONE) is None


def test_lossless_beats_higher_bitrate_lossy():
    lossy = t("S", "B", bitrate=320_000)
    lossless = t("S", "B", bitrate=100_000, lossless=True)
    assert pick_keeper([lossy, lossless]) is lossless


def test_edit_invalidates_cached_key():
    a, b = t("One", "Band"), t("Two", "Band")
    assert find_duplicate_groups([a, b]) == []
    b.title = "One"
    b.reset_cache()
    assert find_duplicate_groups([a, b]) == [[a, b]]
