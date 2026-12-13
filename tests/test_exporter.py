import csv
import pytest

from musiccsv.core.exporter import (
    FAVORITES_PLAYLIST_NAME, MODE_FAVORITES, TMM_COLUMNS, ExportError, ExportOptions,
    export_csv, plan_export,
)
from musiccsv.core.models import Track


def trk(title, artist, album="", isrc="", path=None):
    return Track(path=path or f"/m/{title}{artist}.mp3", title=title, artist=artist, album=album, isrc=isrc)


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def test_header_matches_tunemymusic_layout(tmp_path):
    out = tmp_path / "x.csv"
    export_csv([trk("A", "B")], out, ExportOptions())
    assert tuple(read(out)[0]) == TMM_COLUMNS
    assert ",".join(TMM_COLUMNS) == "Track name,Artist name,Album,Playlist name,Type,ISRC,Spotify - id"


def test_rows_and_playlist_columns(tmp_path):
    out = tmp_path / "x.csv"
    export_csv([trk("Halo", "Beyoncé", "I Am...", "USSM10803800")], out, ExportOptions(playlist_name="Road Trip"))
    assert read(out)[1] == ["Halo", "Beyoncé", "I Am...", "Road Trip", "Playlist", "USSM10803800", ""]


def test_favorites_mode(tmp_path):
    out = tmp_path / "x.csv"
    export_csv([trk("A", "B")], out, ExportOptions(mode=MODE_FAVORITES, playlist_name="ignored"))
    assert read(out)[1][3:5] == [FAVORITES_PLAYLIST_NAME, "Favorite"]


def test_utf8_without_bom_by_default_and_with_bom_on_request(tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    tracks = [trk("夜に駆ける", "YOASOBI"), trk("Ça ira", "Édith")]
    export_csv(tracks, a, ExportOptions())
    export_csv(tracks, b, ExportOptions(utf8_bom=True))
    assert not a.read_bytes().startswith(b"\xef\xbb\xbf")
    assert b.read_bytes().startswith(b"\xef\xbb\xbf")
    assert read(a)[1][0] == "夜に駆ける" and read(a)[2][1] == "Édith"
    # BOM-aware readers (Excel, utf-8-sig, browsers) see clean data...
    with open(b, encoding="utf-8-sig", newline="") as fh:
        assert next(csv.reader(fh))[0] == "Track name"
    # ...whereas a naive utf-8 reader does not, which is why the BOM is off by default.
    assert read(b)[0][0] != "Track name"


def test_commas_quotes_and_newlines_survive(tmp_path):
    out = tmp_path / "x.csv"
    export_csv([trk('He said "hi", twice', "A\nB")], out, ExportOptions())
    row = read(out)[1]
    assert row[0] == 'He said "hi", twice'
    assert row[1] == "A B"  # newline flattened, never breaks the row


def test_invalid_isrc_is_dropped(tmp_path):
    out = tmp_path / "x.csv"
    export_csv([trk("A", "B", isrc="not-an-isrc"), trk("C", "D", isrc="us-rc1-76-07839")], out, ExportOptions())
    rows = read(out)
    assert rows[1][5] == "" and rows[2][5] == "USRC17607839"


def test_skip_incomplete_and_duplicates():
    tracks = [trk("A", "B"), trk("a", "b"), trk("", "B"), trk("C", ""), trk("D", "E")]
    plan = plan_export(tracks, ExportOptions())
    assert [t.title for t in plan.tracks] == ["A", "D"]
    assert len(plan.skipped_incomplete) == 2 and len(plan.skipped_duplicates) == 1


def test_options_can_keep_everything():
    tracks = [trk("A", "B"), trk("A", "B"), trk("", "B")]
    plan = plan_export(tracks, ExportOptions(skip_incomplete=False, skip_duplicates=False))
    assert plan.count == 3


def test_split_into_several_files(tmp_path):
    out = tmp_path / "lib.csv"
    tracks = [trk(f"T{i}", "Artist") for i in range(25)]
    result = export_csv(tracks, out, ExportOptions(max_tracks_per_file=10, playlist_name="Big"))
    assert [p.name for p in result.files] == ["lib_part01.csv", "lib_part02.csv", "lib_part03.csv"]
    sizes = [len(read(p)) - 1 for p in result.files]
    assert sizes == [10, 10, 5]
    assert read(result.files[2])[1][3] == "Big (3 of 3)"
    assert not out.exists()  # the unsplit name is not created


def test_csv_extension_added(tmp_path):
    result = export_csv([trk("A", "B")], tmp_path / "noext", ExportOptions())
    assert result.files[0].name == "noext.csv" and result.files[0].exists()


def test_nothing_to_export_raises(tmp_path):
    with pytest.raises(ExportError):
        export_csv([trk("", "")], tmp_path / "x.csv", ExportOptions())


def test_unwritable_destination_raises_friendly_error_and_leaves_no_temp_files(tmp_path):
    missing_dir = tmp_path / "does" / "not" / "exist"
    with pytest.raises(ExportError):
        export_csv([trk("A", "B")], missing_dir / "x.csv", ExportOptions())
    assert not list(tmp_path.rglob("*.part"))


def test_existing_file_is_replaced_atomically(tmp_path):
    out = tmp_path / "x.csv"
    out.write_text("old content")
    export_csv([trk("A", "B")], out, ExportOptions())
    assert read(out)[1][0] == "A"
    assert not list(tmp_path.glob("*.part"))


def test_large_library_export(tmp_path):
    tracks = [trk(f"Title {i}", f"Artist {i % 500}", f"Album {i % 50}") for i in range(30_000)]
    result = export_csv(tracks, tmp_path / "big.csv", ExportOptions())
    assert result.tracks_written == 30_000
    assert len(read(result.files[0])) == 30_001
