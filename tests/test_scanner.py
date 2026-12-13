import os
import sys
from pathlib import Path

import pytest

from musiccsv.core.scanner import discover_audio_files, path_key, read_tracks_in_batches


def touch(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


@pytest.fixture
def tree(tmp_path):
    touch(tmp_path / "a.mp3")
    touch(tmp_path / "B.FLAC")  # upper-case extension
    touch(tmp_path / "notes.txt")
    touch(tmp_path / "._a.mp3")  # macOS sidecar
    touch(tmp_path / "sub" / "c.m4a")
    touch(tmp_path / "sub" / "deeper" / "d.ogg")
    touch(tmp_path / ".hidden" / "e.mp3")
    return tmp_path


def names(result):
    return sorted(os.path.basename(p) for p in result.paths)


def test_recursive_scan(tree):
    r = discover_audio_files([str(tree)], recursive=True)
    assert names(r) == ["B.FLAC", "a.mp3", "c.m4a", "d.ogg"]


def test_non_recursive_scan(tree):
    r = discover_audio_files([str(tree)], recursive=False)
    assert names(r) == ["B.FLAC", "a.mp3"]


def test_mixed_files_and_folders_without_double_counting(tree):
    r = discover_audio_files([str(tree / "a.mp3"), str(tree), str(tree / "a.mp3")])
    assert names(r).count("a.mp3") == 1


def test_explicit_unsupported_file_is_reported(tree):
    r = discover_audio_files([str(tree / "notes.txt")])
    assert r.paths == [] and len(r.unsupported) == 1


def test_missing_path_is_reported(tmp_path):
    r = discover_audio_files([str(tmp_path / "nope")])
    assert r.paths == [] and "Not found" in r.problems[0]


def test_already_loaded_files_are_skipped(tree):
    known = {path_key(str(tree / "a.mp3"))}
    r = discover_audio_files([str(tree)], known=known)
    assert "a.mp3" not in names(r) and r.already_loaded == 1


def test_cancel_stops_early(tree):
    r = discover_audio_files([str(tree)], is_cancelled=lambda: True)
    assert r.paths == []


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlink_loop_does_not_hang(tree):
    os.symlink(tree, tree / "sub" / "loop")
    r = discover_audio_files([str(tree)])
    assert names(r).count("c.m4a") == 1


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs non-root POSIX permissions")
def test_unreadable_folder_is_reported_not_fatal(tree):
    locked = tree / "locked"
    touch(locked / "x.mp3")
    locked.chmod(0)
    try:
        r = discover_audio_files([str(tree)])
        assert "a.mp3" in names(r)
        assert any("locked" in p for p in r.problems)
    finally:
        locked.chmod(0o755)


def test_batches_are_ordered_and_complete(tmp_path):
    paths = []
    for i in range(530):
        paths.append(str(touch(tmp_path / f"Artist - Song {i:04d}.mp3")))  # not real audio: errors are fine
    batches = list(read_tracks_in_batches(paths, batch_size=200, workers=4))
    assert [len(b) for b in batches] == [200, 200, 130]
    flat = [t.path for b in batches for t in b]
    assert flat == paths


def test_batches_stop_when_cancelled(tmp_path):
    paths = [str(touch(tmp_path / f"s{i}.mp3")) for i in range(500)]
    seen = []
    cancel = lambda: len(seen) >= 1  # noqa: E731
    for batch in read_tracks_in_batches(paths, batch_size=100, is_cancelled=cancel):
        seen.append(batch)
    assert len(seen) == 1
