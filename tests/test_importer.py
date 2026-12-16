"""The recordings finder in importer.py, against a made-up folder tree.

The real finder looks through Documents, Downloads and similar folders. Here the list of places
is replaced, so only the temporary tree built below is ever read.
"""
import os
import struct
import wave

import pytest

import importer as I


def _wav(path, seconds=2.0, rate=8000):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(rate * seconds))


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)


@pytest.fixture(autouse=True)
def only_given_folders(monkeypatch):
    """Search nothing but the folders a test passes in."""
    monkeypatch.setattr(I, "candidate_locations", lambda extra_dirs=None: [
        (os.path.basename(d.rstrip("\\/")) or d, d, 4) for d in (extra_dirs or []) if d])


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("recordings"))
    _wav(os.path.join(root, "a.wav"), 2.0)
    _wav(os.path.join(root, "sub", "WhatsApp Audio 2026-12-01 at 10.00.00.wav"), 3.5)
    _wav(os.path.join(root, "1", "2", "3", "4", "deep4.wav"))
    _wav(os.path.join(root, "1", "2", "3", "4", "5", "too_deep.wav"))
    _wav(os.path.join(root, ".hidden", "x.wav"))
    _wav(os.path.join(root, "node_modules", "y.wav"))
    _write(os.path.join(root, "tiny.mp3"), b"x" * 10)
    _write(os.path.join(root, "notes.txt"), b"hello" * 1000)
    # m4a with a moov/mvhd box: 90 s
    mvhd = b"\0\0\0\0" + b"\0" * 8 + struct.pack(">II", 1000, 90000) + b"\0" * 80
    moov = struct.pack(">I4s", 8 + 8 + len(mvhd), b"moov") + struct.pack(">I4s", 8 + len(mvhd), b"mvhd") + mvhd
    _write(os.path.join(root, "voice.m4a"), struct.pack(">I4s", 16, b"ftyp") + b"M4A \0\0\0\0"
           + struct.pack(">I4s", 3008, b"mdat") + b"\0" * 3000 + moov)

    # Ogg Opus: 10 s (granule 480000 + pre-skip 312)
    def page(granule, payload, flags=0):
        return b"OggS\0" + bytes([flags]) + struct.pack("<qIII", granule, 1, 0, 0) + bytes([1, len(payload)]) + payload
    head = b"OpusHead\x01\x01" + struct.pack("<H", 312) + struct.pack("<I", 48000) + b"\0\0\0"
    _write(os.path.join(root, "ptt.opus"), page(0, head, 2) + page(0, b"OpusTags" + b"\0" * 8) + b"\0" * 3000
           + page(480312, b"\0" * 50, 4))
    # MP3, constant 128 kbit/s at 44.1 kHz: 64000 bytes is 4 s
    _write(os.path.join(root, "song.mp3"), (bytes([0xFF, 0xFB, 0x90, 0x00]) + b"\0" * 413) * (64000 // 417))
    junction = os.path.join(root, "junction")
    try:
        import _winapi
        _winapi.CreateJunction(os.path.join(root, "sub"), junction)
    except Exception:
        pass                                  # not Windows, or not allowed: the link check is simply not exercised
    yield root
    if os.path.lexists(junction):
        os.rmdir(junction)


@pytest.fixture(scope="module")
def found(tree):
    monkey = pytest.MonkeyPatch()
    monkey.setattr(I, "candidate_locations", lambda extra_dirs=None: [(os.path.basename(tree), tree, 4)])
    try:
        return {os.path.relpath(r["path"], tree): r for r in I.find_recordings([tree], limit=5000)}
    finally:
        monkey.undo()


def test_finds_media_and_skips_deep_hidden_small_and_linked(found):
    assert sorted(found) == sorted([
        "a.wav", os.path.join("sub", "WhatsApp Audio 2026-12-01 at 10.00.00.wav"),
        os.path.join("1", "2", "3", "4", "deep4.wav"), "voice.m4a", "ptt.opus", "song.mp3"])


def test_record_shape_and_order(found):
    assert all(set(r) == {"path", "name", "size", "modified", "duration", "source"} for r in found.values())
    assert found["a.wav"]["source"] == os.path.basename(os.path.dirname(found["a.wav"]["path"]))


def test_newest_first_and_limit(tree):
    got = I.find_recordings([tree], limit=3, durations=False)
    assert len(got) == 3
    assert [r["modified"] for r in got] == sorted((r["modified"] for r in got), reverse=True)


@pytest.mark.parametrize("name, seconds", [("a.wav", 2.0), ("voice.m4a", 90.0), ("ptt.opus", 10.0), ("song.mp3", 4)])
def test_durations(found, name, seconds):
    assert round(found[name]["duration"], 1) == pytest.approx(seconds, abs=0.5)


def test_unreadable_files_have_no_duration(tree):
    assert I.probe_duration(os.path.join(tree, "tiny.mp3")) is None
    assert I.probe_duration(os.path.join(tree, "nope.m4a")) is None


def test_missing_folders_are_ignored(tmp_path):
    assert I.find_recordings([str(tmp_path / "does" / "not" / "exist"), None, ""], limit=1, durations=False) == []


@pytest.mark.parametrize("name, label, want", [
    ("WhatsApp Audio 2026-12-01 at 10.00.00.ogg", "Downloads", "WhatsApp"),
    ("PTT-20261201-WA0003.opus", "Downloads", "WhatsApp"),
    ("GMT20261201-100000_Recording.m4a", "Documents", "Zoom"),
    ("audio_2026-12-01_10-00-00.ogg", "Downloads", "Telegram"),
    ("Recording (3).m4a", "Documents", "Sound Recorder"),
    ("song.mp3", "Downloads", "Downloads"),
    ("WhatsApp Audio.ogg", "Zoom", "Zoom"),            # a specific folder label wins over the file name
])
def test_source_hints(name, label, want):
    assert I._source_for(name, label) == want


def test_large_folder_respects_limit(tmp_path):
    for i in range(1500):
        _write(str(tmp_path / f"rec{i:04d}.ogg"), b"\0" * 2100)
    assert len(I.find_recordings([str(tmp_path)], limit=500, durations=False)) == 500


def test_formatting():
    assert [I.format_size(x) for x in (500, 1536, 3_400_000, 5_000_000_000)] == \
        ["500 bytes", "1.5 KB", "3.2 MB", "4.7 GB"]
    assert [I.format_duration(x) for x in (None, 5, 272, 3723)] == ["", "0:05", "4:32", "1:02:03"]
