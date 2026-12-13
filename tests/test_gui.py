"""GUI tests run headlessly with Qt's offscreen platform."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from musiccsv.core.models import Track
from musiccsv.gui.dialogs import BatchEditDialog, DuplicatesDialog, ExportDialog
from musiccsv.gui.track_model import (
    COLUMN_INDEX, FILTER_DUPLICATES, FILTER_GUESSED, FILTER_MISSING_REQUIRED,
    TrackFilterProxy, TrackTableModel,
)


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setOrganizationName("MusicCSVTests")
    application.setApplicationName("tests")
    return application


@pytest.fixture
def model(app):
    return TrackTableModel()


def trk(title, artist, album="", path=None, **kw):
    return Track(path=path or f"/music/{artist}-{title}-{album}.mp3", title=title, artist=artist, album=album, **kw)


def cell(model, row, key):
    return model.index(row, COLUMN_INDEX[key])


def test_add_and_display(model):
    model.add_tracks([trk("A", "X"), trk("B", "Y", "Alb")])
    assert model.rowCount() == 2
    assert model.data(cell(model, 1, "album")) == "Alb"
    assert model.data(cell(model, 0, "status")) == "OK"


def test_editing_updates_track_and_clears_guessed_marker(model):
    t = trk("A", "X")
    t.guessed = {"artist"}
    model.add_tracks([t])
    assert model.setData(cell(model, 0, "artist"), "  New   Artist ")
    assert t.artist == "New Artist" and "artist" not in t.guessed
    assert not model.setData(cell(model, 0, "artist"), "New Artist")  # unchanged
    assert not model.setData(cell(model, 0, "path"), "x")  # read-only column


def test_duplicates_flagged_live_when_editing(model):
    a, b = trk("Song", "Band", path="/a.mp3"), trk("Other", "Band", path="/b.mp3")
    model.add_tracks([a, b])
    assert model.stats().duplicate_copies == 0
    model.setData(cell(model, 1, "title"), "song")
    assert model.stats().duplicate_copies == 1
    assert model.is_duplicate(a) and model.is_duplicate(b)
    assert "Duplicate" in model.data(cell(model, 0, "status"))
    model.setData(cell(model, 1, "title"), "Different")
    assert model.stats().duplicate_copies == 0 and not model.is_duplicate(a)


def test_remove_and_undo_by_readding(model):
    tracks = [trk(f"T{i}", "A", path=f"/m/{i}.mp3") for i in range(10)]
    model.add_tracks(tracks)
    removed = model.remove_rows([1, 2, 3, 7])
    assert [t.title for t in removed] == ["T1", "T2", "T3", "T7"]
    assert [t.title for t in model.tracks()] == ["T0", "T4", "T5", "T6", "T8", "T9"]
    assert model.known_paths().isdisjoint({os.path.normcase(os.path.abspath("/m/1.mp3"))})
    model.add_tracks(removed)
    assert model.rowCount() == 10


def test_fragmented_removal_uses_reset_path(model):
    model.add_tracks([trk(f"T{i}", "A", path=f"/m/{i}.mp3") for i in range(1000)])
    removed = model.remove_rows(range(0, 1000, 2))  # 500 separate runs
    assert len(removed) == 500 and model.rowCount() == 500
    assert all(int(t.title[1:]) % 2 == 1 for t in model.tracks())


def test_batch_set_and_swap(model):
    model.add_tracks([trk("One", "", path="/1.mp3"), trk("Two", "Keep", path="/2.mp3"), trk("Artist", "Title", path="/3.mp3")])
    assert model.set_field([0, 1], "artist", "Group", only_if_empty=True) == 1
    assert [t.artist for t in model.tracks()] == ["Group", "Keep", "Title"]
    assert model.set_field([0, 1], "album", "Shared") == 2
    assert model.swap_title_artist([2]) == 1
    assert (model.track_at(2).title, model.track_at(2).artist) == ("Title", "Artist")


def test_isrc_and_year_normalisation(model):
    model.add_tracks([trk("A", "B")])
    model.setData(cell(model, 0, "isrc"), "us-rc1-76-07839")
    model.setData(cell(model, 0, "year"), "Released 1999!")
    t = model.track_at(0)
    assert t.isrc == "USRC17607839" and t.year == "1999"


def test_filter_proxy(model):
    guessed = trk("G", "A", path="/g.mp3"); guessed.guessed = {"title"}
    model.add_tracks([trk("Halo", "Beyoncé", "I Am", "/1.mp3"), trk("", "X", path="/2.mp3"), guessed,
                      trk("Dup", "Z", path="/3.mp3"), trk("dup", "z", path="/4.mp3")])
    proxy = TrackFilterProxy()
    proxy.setSourceModel(model)
    assert proxy.rowCount() == 5
    proxy.set_mode(FILTER_MISSING_REQUIRED); assert proxy.rowCount() == 1
    proxy.set_mode(FILTER_GUESSED); assert proxy.rowCount() == 1
    proxy.set_mode(FILTER_DUPLICATES); assert proxy.rowCount() == 2
    proxy.set_mode("all")
    proxy.set_search_text("beyonc i am"); assert proxy.rowCount() == 1  # every word must match
    proxy.set_search_text("/2.mp3"); assert proxy.rowCount() == 1  # path is searchable
    proxy.set_search_text(""); assert proxy.rowCount() == 5


def test_sorting_numeric_columns(model):
    a, b, c = trk("A", "x", path="/a"), trk("B", "x", path="/b"), trk("C", "x", path="/c")
    a.duration, b.duration, c.duration = 100, 9, 20
    model.add_tracks([a, b, c])
    proxy = TrackFilterProxy(); proxy.setSourceModel(model)
    proxy.sort(COLUMN_INDEX["duration"], Qt.SortOrder.AscendingOrder)
    assert [proxy.index(i, 0).data() for i in range(3)] == ["B", "C", "A"]  # 9 < 20 < 100, not text order


def test_duplicates_dialog_preselects_best_quality(app):
    low = trk("S", "B", path="/low.mp3", bitrate=128000)
    high = trk("S", "B", path="/high.flac", bitrate=900000, lossless=True)
    other = trk("Z", "Q", path="/z.mp3")
    dlg = DuplicatesDialog([low, other, high])
    assert dlg.tracks_to_remove() == [low]
    dlg.combo.setCurrentIndex(dlg.combo.findData("first"))
    assert dlg.tracks_to_remove() == [high]
    dlg.combo.setCurrentIndex(dlg.combo.findData("none"))
    assert dlg.tracks_to_remove() == []
    assert not dlg.remove_button.isEnabled()


def test_export_dialog_summary_and_options(app):
    tracks = [trk("A", "B", path="/1"), trk("a", "b", path="/2"), trk("", "B", path="/3")]
    dlg = ExportDialog(tracks, QSettings("MusicCSVTests", "export"))
    assert "<b>1</b> track" in dlg.summary.text()
    dlg.chk_dups.setChecked(False)
    assert "<b>2</b> tracks" in dlg.summary.text()
    dlg.rb_favorites.setChecked(True)
    assert dlg.options().mode == "favorites" and not dlg.name_edit.isEnabled()
    dlg.path_edit.setText("/tmp/whatever")
    assert dlg.destination() == "/tmp/whatever.csv"


def test_batch_dialog_values(app):
    dlg = BatchEditDialog(3)
    dlg.field_combo.setCurrentIndex(dlg.field_combo.findData("album"))
    dlg.value_edit.setText("X"); dlg.only_empty.setChecked(True)
    assert dlg.values() == ("album", "X", True)


def test_main_window_end_to_end(app, tmp_path, audio_dir):
    """Scan a folder in the background, edit, de-duplicate, export, verify the CSV."""
    import csv
    import shutil

    from musiccsv.core import exporter
    from musiccsv.gui.main_window import MainWindow

    QSettings().clear()
    lib = tmp_path / "lib"
    shutil.copytree(audio_dir, lib)
    shutil.copy(lib / "t.mp3", lib / "copy_of_mp3.mp3")  # same tags -> duplicate

    w = MainWindow()
    w.show()
    w.start_scan([str(lib)])
    deadline = time.time() + 30
    while w._worker is not None and time.time() < deadline:
        app.processEvents(); time.sleep(0.01)
    app.processEvents()
    assert w.model.rowCount() == 8
    assert w.model.stats().duplicate_copies == 1

    # scanning the same folder again adds nothing
    w.start_scan([str(lib)])
    while w._worker is not None and time.time() < deadline:
        app.processEvents(); time.sleep(0.01)
    assert w.model.rowCount() == 8

    dups = w.model.tracks()
    doomed = [t for t in dups if t.filename == "copy_of_mp3.mp3"]
    w.model.remove_tracks(doomed)
    assert w.model.stats().duplicate_copies == 0 and w.model.rowCount() == 7

    out = tmp_path / "out.csv"
    result = exporter.export_csv(w.model.tracks(), out, exporter.ExportOptions(playlist_name="Test"))
    assert result.tracks_written == 7
    rows = list(csv.reader(open(out, encoding="utf-8", newline="")))
    assert rows[0][0] == "Track name" and {r[0] for r in rows[1:]} >= {"MP3 Title", "FLAC Title", "WAV Title"}
    w.close()


def test_100k_track_library_is_responsive(model):
    n = 100_000
    tracks = [trk(f"Song {i}", f"Artist {i % 2000}", f"Album {i % 300}", path=f"/m/{i}.mp3") for i in range(n)]
    for t in tracks[:3000]:
        t.guessed = {"artist"}
    t0 = time.perf_counter()
    for i in range(0, n, 200):  # same batch size as the scanner
        model.add_tracks(tracks[i : i + 200])
    add_time = time.perf_counter() - t0
    assert model.rowCount() == n

    t0 = time.perf_counter(); stats = model.stats(); stats_time = time.perf_counter() - t0
    proxy = TrackFilterProxy(); proxy.setSourceModel(model)
    t0 = time.perf_counter(); proxy.set_search_text("artist 17 song 99"); matches = proxy.rowCount(); filter_time = time.perf_counter() - t0  # rowCount() forces the lazy filter
    t0 = time.perf_counter(); removed = model.remove_rows(range(0, n, 3)); remove_time = time.perf_counter() - t0
    print(f"\n100k: add={add_time:.2f}s stats={stats_time:.2f}s filter={filter_time:.2f}s remove33k={remove_time:.2f}s")
    assert matches > 0 and stats.total == n and len(removed) == 33_334
    assert add_time < 10 and stats_time < 2 and filter_time < 3 and remove_time < 5
