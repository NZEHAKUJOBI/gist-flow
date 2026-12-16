"""Find voice notes and recordings on this PC and hand them to Gist Flow for transcription.

``find_recordings()`` looks in the places recordings usually land on Windows
(Downloads, Desktop, Documents, Music, Videos, Sound Recorder, OneDrive, Zoom,
Teams, WhatsApp, Telegram, Phone Link, USB sticks and voice recorders) and
returns what it found, newest first. It only reads folder listings and a few
bytes of each file to work out its length; nothing is copied, changed or
uploaded, and it never raises on folders it is not allowed to open.

``ImportDialog`` shows that list with search and filters and calls
``on_import(paths)`` with the files the user ticked.

Phones plugged in by cable show up in Explorer through MTP and have no real
folder path, so they cannot be scanned: copy the recordings to the PC first, or
use "Browse folder..." on a synced folder.
"""

from __future__ import annotations

import glob
import os
import queue
import re
import stat
import struct
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from tkinter import filedialog

import customtkinter as ctk

try:                                   # Pillow draws the smooth tick boxes
    from PIL import Image, ImageDraw, ImageTk
except ImportError:                    # without it they are plain squares
    Image = ImageDraw = ImageTk = None

from theme import ACCENT, ACCENT_SOFT, BORDER, CARD, GREEN, INK, MUTED, PAGE

AUDIO_EXTENSIONS = (".m4a", ".mp3", ".wav", ".ogg", ".opus", ".oga", ".aac", ".flac", ".wma", ".amr")
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".mov", ".webm", ".3gp", ".m4v", ".avi")
EXTENSIONS = AUDIO_EXTENSIONS + VIDEO_EXTENSIONS
MIN_SIZE = 2048                      # smaller files are empty or broken recordings
MAX_FOLDERS = 8000                   # stop walking after this many folders, whatever happens

_SKIP_FOLDERS = {"node_modules", "__pycache__", "venv", "env", "site-packages", "appdata", "application data",
                 "windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
                 "system volume information", "ebwebview", "cache", "code cache", "gpucache", "steamapps",
                 "my music", "my videos", "my pictures"}
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_HIDDEN = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000     # offline / recall on open / recall on data access

# File names that give the app away, whichever folder the file was saved to.
_NAME_HINTS = (
    (re.compile(r"^(?:WhatsApp (?:Audio|Ptt|Video)|PTT-\d{8}-WA|AUD-\d{8}-WA|VID-\d{8}-WA)", re.I), "WhatsApp"),
    (re.compile(r"^(?:audio|voice|video)_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}|^audio_\d+@", re.I), "Telegram"),
    (re.compile(r"^GMT\d{8}-\d{6}_Recording|^zoom_\d+|^(?:audio|video)\d{10}\.", re.I), "Zoom"),
    (re.compile(r"-\d{8}_\d{6}-Meeting Recording", re.I), "Teams"),
    (re.compile(r"^Recording(?: \(\d+\))?\.(?:m4a|wav|mp3|wma)$", re.I), "Sound Recorder"),
    (re.compile(r"^(?:New Recording|Voice Memo|Voice \d{3})", re.I), "Voice memo"),
)
_GENERIC = {"Downloads", "Desktop", "Documents", "Music", "Videos", "OneDrive"}


# ================================================================ locations
def _known_folders():
    """Documents, Music, Videos, Desktop and Downloads as Windows has them (they may be redirected)."""
    home = os.path.expanduser("~")
    found = {name: os.path.join(home, name) for name in ("Downloads", "Desktop", "Documents", "Music", "Videos")}
    try:
        import winreg
        keys = {"Downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "Desktop": "Desktop", "Documents": "Personal",
                "Music": "My Music", "Videos": "My Video"}
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            for name, value in keys.items():
                try:
                    found[name] = os.path.expandvars(winreg.QueryValueEx(key, value)[0])
                except OSError:
                    pass
    except (ImportError, OSError):
        pass
    return found


def _removable_drives():
    """Drive letters of USB sticks, SD cards and voice recorders that are plugged in."""
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        mask = kernel.GetLogicalDrives()
        return [f"{letter}:\\" for i, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
                if mask >> i & 1 and letter not in "AB" and kernel.GetDriveTypeW(f"{letter}:\\") == 2]
    except (AttributeError, OSError):
        return []


def app_output_folder():
    """Gist Flow's own recordings folder, which is left out of the scan by default."""
    return os.path.join(_known_folders()["Documents"], "Gist Flow")


def candidate_locations(extra_dirs=None):
    """Every place worth looking, whether or not it exists: ``[(label, path, depth), ...]``.

    ``depth`` is how many folder levels below ``path`` are searched.
    """
    home = os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    roaming = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
    known = _known_folders()
    docs, videos, downloads, music = known["Documents"], known["Videos"], known["Downloads"], known["Music"]

    spots = [(os.path.basename(d.rstrip("\\/")) or d, d, 4) for d in (extra_dirs or []) if d]
    spots += [
        ("Sound Recorder", os.path.join(docs, "Sound recordings"), 2),
        ("Sound Recorder", os.path.join(docs, "Sound Recordings"), 2),
        ("Zoom", os.path.join(docs, "Zoom"), 3),
        ("Zoom", os.path.join(videos, "Zoom"), 3),
        ("Teams", os.path.join(videos, "Teams"), 2),
        ("Teams", os.path.join(docs, "Recordings"), 2),
        ("Teams", os.path.join(downloads, "Teams"), 2),
        ("Telegram", os.path.join(downloads, "Telegram Desktop"), 2),
        ("Screen recording", os.path.join(videos, "Captures"), 1),
        ("Screen recording", os.path.join(videos, "Screen Recordings"), 1),
        ("OBS", os.path.join(videos, "OBS"), 2),
        ("Audacity", os.path.join(docs, "Audacity"), 2),
        ("Voice recordings", os.path.join(music, "Recordings"), 2),
    ]
    for pattern, label, depth in (
            (os.path.join(local, "Packages", "*WhatsApp*", "LocalState"), "WhatsApp", 6),
            (os.path.join(docs, "WhatsApp*"), "WhatsApp", 3),
            (os.path.join(downloads, "WhatsApp*"), "WhatsApp", 3),
            (os.path.join(roaming, "Telegram Desktop", "tdata", "user_data*", "media_cache"), "Telegram", 1),
            (os.path.join(local, "Packages", "Microsoft.YourPhone_*", "LocalCache", "Indexed"), "Phone Link", 4),
            (os.path.join(local, "Packages", "*SoundRecorder*", "LocalState"), "Sound Recorder", 3)):
        spots += [(label, path, depth) for path in glob.glob(pattern) if os.path.isdir(path)]

    clouds = {os.environ.get(name, "") for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")}
    clouds |= set(glob.glob(os.path.join(home, "OneDrive*")))
    for cloud in sorted(c for c in clouds if c):
        spots += [("Sound Recorder", os.path.join(cloud, "Documents", "Sound recordings"), 2),
                  ("Teams", os.path.join(cloud, "Recordings"), 2),
                  ("Zoom", os.path.join(cloud, "Documents", "Zoom"), 3)]
        spots += [("OneDrive", os.path.join(cloud, sub), depth)
                  for sub, depth in (("Documents", 3), ("Desktop", 2), ("Music", 3), ("Videos", 3),
                                     ("Attachments", 1), ("Voice Recordings", 2))]
    spots += [("iCloud Drive", os.path.join(home, "iCloudDrive"), 3), ("Dropbox", os.path.join(home, "Dropbox"), 3),
              ("Google Drive", os.path.join(home, "Google Drive"), 3)]
    spots += [(f"USB drive ({drive[:2]})", drive, 3) for drive in _removable_drives()]
    spots += [("Downloads", downloads, 2), ("Desktop", known["Desktop"], 2), ("Documents", docs, 3),
              ("Music", music, 3), ("Videos", videos, 3)]
    return spots


def existing_locations(extra_dirs=None):
    """``candidate_locations`` narrowed to folders that exist here, without duplicates."""
    seen, out = set(), []
    for label, path, depth in candidate_locations(extra_dirs):
        key = os.path.normcase(os.path.normpath(path))
        try:
            if key not in seen and os.path.isdir(path):
                seen.add(key)
                out.append((label, os.path.normpath(path), depth))
        except OSError:
            pass
    return out


# ================================================================= scanning
def _is_link(entry):
    """True for symlinks and junctions, which are never followed."""
    try:
        if entry.is_symlink():
            return True
        if hasattr(entry, "is_junction") and entry.is_junction():
            return True
        return bool(getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0) & _REPARSE)
    except OSError:
        return True


def _source_for(name, label):
    """Prefer what the file name says ("WhatsApp Audio ...") over a generic folder label."""
    if label in _GENERIC:
        for pattern, source in _NAME_HINTS:
            if pattern.search(name):
                return source
    return label


def _record(path, source, info=None):
    """The dict describing one recording, or None when the file cannot be read."""
    try:
        info = info or os.stat(path)
    except OSError:
        return None
    name = os.path.basename(path)
    return {"path": os.path.normpath(path), "name": name, "size": info.st_size, "modified": info.st_mtime,
            "duration": None, "source": _source_for(name, source),
            "_cloud": bool(getattr(info, "st_file_attributes", 0) & _CLOUD_ONLY)}


def _walk(root, depth, label, visited, skip, found, state):
    """Collect recordings under ``root``, at most ``depth`` levels down. Never raises."""
    stack = [(root, depth)]
    while stack and not state["stop"]:
        folder, left = stack.pop()
        key = os.path.normcase(os.path.normpath(folder))
        if key in visited or key in skip:
            continue
        visited.add(key)
        state["folders"] += 1
        if state["folders"] > MAX_FOLDERS or time.monotonic() > state["deadline"]:
            state["stop"] = True
            break
        try:
            entries = os.scandir(folder)
        except OSError:
            continue
        with entries:
            while True:
                try:
                    entry = next(entries)
                except StopIteration:
                    break
                except OSError:
                    break
                try:
                    name = entry.name
                    if entry.is_dir(follow_symlinks=False):
                        if left > 0 and name[:1] not in ".$" and name.lower() not in _SKIP_FOLDERS \
                                and not _is_link(entry):
                            attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                            if not attributes & _HIDDEN:
                                stack.append((entry.path, left - 1))
                    elif name.lower().endswith(EXTENSIONS):
                        info = entry.stat()
                        if info.st_size >= MIN_SIZE:
                            record = _record(entry.path, label, info)
                            if record:
                                found[os.path.normcase(record["path"])] = record
                except OSError:
                    continue


def find_recordings(extra_dirs=None, limit=500, include_app_folder=False, max_seconds=15.0, durations=True):
    """Find audio and video recordings on this PC, newest first.

    Each result is ``{"path", "name", "size" (bytes), "modified" (epoch seconds),
    "duration" (seconds or None), "source" (a label such as "WhatsApp")}``.

    ``extra_dirs`` are searched as well (four levels deep). The app's own
    ``Documents\\Gist Flow`` folder is skipped unless ``include_app_folder``.
    The walk is bounded: fixed depth per place, no links or junctions, no hidden
    or system folders, and it gives up after ``max_seconds``. Safe to call from
    a thread; never raises on folders it cannot read.
    """
    started = time.monotonic()
    state = {"stop": False, "folders": 0, "deadline": started + max_seconds}
    skip = set() if include_app_folder else {os.path.normcase(os.path.normpath(app_output_folder()))}
    visited, found = set(), {}
    places = existing_locations(extra_dirs)
    # specific places first (longest path), so a file in Documents\Zoom is labelled Zoom, not Documents
    order = sorted(range(len(places)), key=lambda i: (-len(places[i][1]), i))
    for i in order:
        label, path, depth = places[i]
        _walk(path, depth, label, visited, skip, found, state)
        if state["stop"]:
            break
    records = sorted(found.values(), key=lambda r: r["modified"], reverse=True)[:max(0, limit)]
    if durations:
        give_up = time.monotonic() + 6.0
        for record in records:
            if time.monotonic() > give_up:
                break
            if not record["_cloud"]:               # opening a cloud-only file would download it
                record["duration"] = probe_duration(record["path"])
    for record in records:
        record.pop("_cloud", None)
    return records


# ================================================================ durations
def _mp4_duration(f):
    """Length from the movie header of an MP4 / M4A / MOV / 3GP file."""
    def atoms(end):
        while f.tell() + 8 <= end:
            start = f.tell()
            size, kind = struct.unpack(">I4s", f.read(8))
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
            elif size == 0:
                size = end - start
            if size < 8:
                return
            yield kind, start, size
            f.seek(start + size)

    f.seek(0, 2)
    total = f.tell()
    f.seek(0)
    for kind, start, size in atoms(total):
        if kind == b"moov":
            f.seek(start + 8)
            for inner, inner_start, _size in atoms(start + size):
                if inner == b"mvhd":
                    f.seek(inner_start + 8)
                    version = f.read(4)[0]
                    if version == 1:
                        f.read(16)
                        scale, length = struct.unpack(">IQ", f.read(12))
                    else:
                        f.read(8)
                        scale, length = struct.unpack(">II", f.read(8))
                    return length / scale if scale and length else None
            return None
    return None


def _wav_duration(f):
    head = f.read(12)
    if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        return None
    rate = None
    while True:
        chunk = f.read(8)
        if len(chunk) < 8:
            return None
        kind, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
        if kind == b"fmt ":
            rate = struct.unpack("<I", f.read(size)[8:12])[0]          # bytes per second
            f.seek(size & 1, 1)
        elif kind == b"data":
            return size / rate if rate else None
        else:
            f.seek(size + (size & 1), 1)


def _ogg_duration(f):
    """Length of an Ogg Opus / Vorbis file (WhatsApp and Telegram voice notes)."""
    head = f.read(4096)
    rate, skip = None, 0
    at = head.find(b"OpusHead")
    if at >= 0:
        rate, skip = 48000, struct.unpack("<H", head[at + 10:at + 12])[0]
    else:
        at = head.find(b"\x01vorbis")
        if at >= 0:
            rate = struct.unpack("<I", head[at + 12:at + 16])[0]
    if not rate:
        return None
    f.seek(0, 2)
    size = f.tell()
    f.seek(max(0, size - 65536))
    tail = f.read()
    at = len(tail)
    while True:
        at = tail.rfind(b"OggS", 0, at)
        if at < 0 or at + 14 > len(tail):
            return None
        granule = struct.unpack("<q", tail[at + 6:at + 14])[0]
        if granule > 0:
            return max(0.0, (granule - skip) / rate)


def _flac_duration(f):
    head = f.read(42)
    if head[:4] != b"fLaC" or len(head) < 26:
        return None
    packed = int.from_bytes(head[18:26], "big")
    rate, samples = packed >> 44, packed & ((1 << 36) - 1)
    return samples / rate if rate and samples else None


_MP3_BITRATES = {(1, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
                 (1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
                 (1, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
                 (2, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
                 (2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
                 (2, 3): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}
_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def _mp3_duration(f, size):
    """Length of an MP3: exact when it has a Xing/Info/VBRI header, else from the bit rate."""
    head = f.read(10)
    offset = 0
    if head[:3] == b"ID3":
        offset = 10 + ((head[6] & 127) << 21 | (head[7] & 127) << 14 | (head[8] & 127) << 7 | (head[9] & 127))
    f.seek(offset)
    data = f.read(16384)
    for i in range(len(data) - 4):
        if data[i] != 0xFF or data[i + 1] & 0xE0 != 0xE0:
            continue
        version_bits, layer_bits = data[i + 1] >> 3 & 3, data[i + 1] >> 1 & 3
        bitrate_index, rate_index = data[i + 2] >> 4, data[i + 2] >> 2 & 3
        if version_bits == 1 or layer_bits == 0 or bitrate_index in (0, 15) or rate_index == 3:
            continue
        layer = 4 - layer_bits
        bitrate = _MP3_BITRATES[(1 if version_bits == 3 else 2, layer)][bitrate_index] * 1000
        rate = _MP3_RATES[version_bits][rate_index]
        per_frame = 384 if layer == 1 else (1152 if layer == 2 or version_bits == 3 else 576)
        frame = data[i:i + 200]
        for tag in (b"Xing", b"Info"):
            at = frame.find(tag)
            if at >= 0 and frame[at + 7] & 1:
                return struct.unpack(">I", frame[at + 8:at + 12])[0] * per_frame / rate
        at = frame.find(b"VBRI")
        if at >= 0:
            return struct.unpack(">I", frame[at + 14:at + 18])[0] * per_frame / rate
        return (size - offset - i) * 8 / bitrate if bitrate else None
    return None


def _amr_duration(f, size):
    """Length of an AMR voice note (old phone recorders): every frame is 20 ms."""
    head = f.read(16)
    if not head.startswith(b"#!AMR\n"):
        return None
    sizes = (13, 14, 16, 18, 20, 21, 27, 32, 6)
    mode = head[6] >> 3 & 15
    return (size - 6) / sizes[mode] * 0.02 if mode < len(sizes) else None


def probe_duration(path):
    """Length of a recording in seconds, read from its header. None when it cannot be told.

    Handles m4a/mp4/mov/3gp, wav, ogg/opus, mp3, flac and amr without any
    decoding, so it takes well under a millisecond per file.
    """
    ext = os.path.splitext(path)[1].lower()
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if ext in (".m4a", ".mp4", ".mov", ".3gp", ".m4v"):
                found = _mp4_duration(f)
            elif ext == ".wav":
                found = _wav_duration(f)
            elif ext in (".ogg", ".opus", ".oga"):
                found = _ogg_duration(f)
            elif ext == ".mp3":
                found = _mp3_duration(f, size)
            elif ext == ".flac":
                found = _flac_duration(f)
            elif ext == ".amr":
                found = _amr_duration(f, size)
            else:
                return None
        return round(found, 1) if found and 0 < found < 60 * 60 * 48 else None
    except Exception:                               # a damaged file must never break the scan
        return None


# ================================================================ formatting
def format_size(size):
    """1536 -> "1.5 KB"."""
    for unit in ("bytes", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "bytes" or size >= 100 else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def format_duration(seconds):
    """272 -> "4:32", 3723 -> "1:02:03", None -> ""."""
    if not seconds:
        return ""
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def format_when(epoch, today=None):
    """"Today 14:32", "Yesterday 09:10", "Mon 14 Dec", or "3 Nov 2025" for other years."""
    when = datetime.fromtimestamp(epoch)
    today = today or date.today()
    days = (today - when.date()).days
    if days == 0:
        return f"Today {when:%H:%M}"
    if days == 1:
        return f"Yesterday {when:%H:%M}"
    if when.year == today.year:
        return f"{when:%a} {when.day} {when:%b}"
    return f"{when.day} {when:%b %Y}"


def _same_path(path):
    return os.path.normcase(os.path.normpath(path))


# =================================================================== dialog
class ImportDialog(ctk.CTkToplevel):
    """Pick recordings found on this PC and import them.

    ``on_import(paths)`` is called with the ticked files (in the order shown)
    and the window closes. Imported paths are remembered in
    ``app.data["imported"]``; folders added with "Browse folder..." in
    ``app.cfg["import_dirs"]``.
    """

    PAGE_SIZE = 80
    RANGES = ("Any time", "Today", "This week", "This month")
    COLUMNS = (("Recording", 0), ("From", 138), ("Date", 124), ("Length", 70), ("Size", 78), ("", 78))

    def __init__(self, app, on_import):
        super().__init__(app, fg_color=PAGE)
        self.app, self.on_import = app, on_import
        self.title("Import recordings")
        self.k = ctk.ScalingTracker.get_window_scaling(self)
        width, height = 1000, 680
        x = app.winfo_rootx() + max(0, (app.winfo_width() - int(width * self.k)) // 2)
        y = app.winfo_rooty() + max(0, (app.winfo_height() - int(height * self.k)) // 2 - 30)
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        self.minsize(860, 520)
        self.transient(app)
        icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gistflow.ico")
        if os.path.exists(icon):
            self.after(260, lambda: self._safe(lambda: self.iconbitmap(icon)))

        self.records, self.selected, self.extra = [], set(), []
        self.limit = self.PAGE_SIZE
        self.range = "Any time"
        self.source = ""
        self.results = queue.Queue()
        self.scanning = False
        self._fonts, self._images, self._search_job = {}, {}, None
        self._shown, self._rows, self._ticks = [], [], {}
        app.cfg.setdefault("import_dirs", [])
        app.data.setdefault("imported", [])
        self.imported = {_same_path(p) for p in app.data["imported"]}

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.after(120, lambda: self._safe(lambda: (self.lift(), self.focus_force())))
        self.scan()
        self._poll()

    # ---------------------------------------------------------------- helpers
    def _safe(self, call):
        try:
            if self.winfo_exists():
                call()
        except tk.TclError:
            pass

    def _c(self, pair):
        if isinstance(pair, (tuple, list)):
            return pair[1] if ctk.get_appearance_mode() == "Dark" else pair[0]
        return pair

    def _px(self, n):
        return int(round(n * self.k))

    def _font(self, base, weight=None):
        key = (base.cget("family"), base.cget("size"), weight or base.cget("weight"))
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(family=key[0], size=-self._px(key[1]), weight=key[2])
        return self._fonts[key]

    def _fit(self, text, font, width):
        """Shorten a file name in the middle so it fits ``width`` pixels (the ending says the most)."""
        if font.measure(text) <= width:
            return text
        tail = text[-12:]
        low, high = 0, max(0, len(text) - 12)
        while low < high:
            mid = (low + high + 1) // 2
            if font.measure(text[:mid] + "…" + tail) <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low].rstrip() + "…" + tail

    def _tick_box(self, on):
        """The tick box as a smooth image, drawn once per state. None without Pillow."""
        if Image is None:
            return None
        key = (on, ctk.get_appearance_mode())
        if key not in self._images:
            size, s = self._px(18), 3
            fill, edge = (self._c(ACCENT), self._c(ACCENT)) if on else (self._c(CARD), self._c(MUTED))
            image = Image.new("RGB", (size * s, size * s), self._c(CARD))
            draw = ImageDraw.Draw(image)
            radius, line = self._px(5) * s, max(1, round(self.k)) * s
            draw.rounded_rectangle((0, 0, size * s - 1, size * s - 1), radius, fill=edge)
            draw.rounded_rectangle((line, line, size * s - 1 - line, size * s - 1 - line), radius - line, fill=fill)
            if on:
                w = size * s
                draw.line((w * 0.24, w * 0.52, w * 0.43, w * 0.70, w * 0.77, w * 0.30), fill=self._c(CARD),
                          width=max(2, int(w * 0.11)), joint="curve")
            self._images[key] = ImageTk.PhotoImage(image.resize((size, size), Image.LANCZOS))
        return self._images[key]

    def _columns(self, width):
        """Where each column starts and how wide it is, for the header and the rows alike."""
        fixed = sum(self._px(w) for _t, w in self.COLUMNS)
        x, out = self._px(40), []
        for _text, w in self.COLUMNS:
            w = self._px(w) if w else max(self._px(140), width - self._px(40) - fixed - self._px(18))
            out.append((x, w))
            x += w
        return out

    # ----------------------------------------------------------------- layout
    def _build(self):
        app = self.app
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=24, pady=20)

        ctk.CTkLabel(wrap, text="Import recordings", font=app.f_title, anchor="w").pack(fill="x")
        self.status = ctk.CTkLabel(wrap, text="Looking for voice notes and recordings on this PC...",
                                   font=app.f_body, text_color=MUTED, anchor="w")
        self.status.pack(fill="x", pady=(2, 14))

        bar = ctk.CTkFrame(wrap, fg_color="transparent")
        bar.pack(fill="x")
        self.search = ctk.CTkEntry(bar, width=230, height=32, font=app.f_small, placeholder_text="Search by name")
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", self._search_typed)
        self.source_menu = ctk.CTkOptionMenu(bar, values=["All sources"], width=180, height=32, font=app.f_small,
                                             dropdown_font=app.f_body, fg_color=CARD, button_color=BORDER,
                                             text_color=INK, button_hover_color=MUTED, dynamic_resizing=False,
                                             command=self._set_source)
        self.source_menu.pack(side="left", padx=(10, 0))
        self.range_switch = ctk.CTkSegmentedButton(bar, values=list(self.RANGES), font=app.f_small, height=32,
                                                   fg_color=BORDER, unselected_color=CARD,
                                                   unselected_hover_color=BORDER, selected_color=ACCENT_SOFT,
                                                   selected_hover_color=ACCENT_SOFT, text_color=INK,
                                                   command=self._set_range)
        self.range_switch.set("Any time")
        self.range_switch.pack(side="right")

        foot = ctk.CTkFrame(wrap, fg_color="transparent")
        foot.pack(side="bottom", fill="x", pady=(14, 0))
        app._ghost(foot, "Browse folder...", self._browse, width=132, height=36).pack(side="left")
        app._ghost(foot, "Add files...", self._add_files, width=104, height=36).pack(side="left", padx=8)
        self.go = app._primary(foot, "Import", self._import, width=190)
        self.go.pack(side="right")
        app._ghost(foot, "Cancel", self._close, width=84, height=36).pack(side="right", padx=8)

        card = app._card(wrap)
        card.pack(fill="both", expand=True, pady=(12, 0))
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 6))
        app._ghost(top, "Select all", lambda: self._select(True), width=86, height=28).pack(side="left")
        app._ghost(top, "Select none", lambda: self._select(False), width=96, height=28).pack(side="left", padx=6)
        self.count = ctk.CTkLabel(top, text="", font=app.f_small, text_color=MUTED)
        self.count.pack(side="right")

        # The list is drawn on a canvas, not built from widgets, so hundreds of rows stay instant.
        holder = tk.Frame(card, bg=self._c(CARD))
        holder.pack(fill="both", expand=True, padx=self._px(12), pady=(0, self._px(10)))
        self.head = tk.Canvas(holder, height=self._px(30), highlightthickness=0, bd=0, bg=self._c(CARD))
        self.head.pack(fill="x")
        tk.Frame(holder, bg=self._c(BORDER), height=max(1, self._px(1))).pack(fill="x")
        self.list = tk.Canvas(holder, highlightthickness=0, bd=0, bg=self._c(CARD), takefocus=0,
                              yscrollincrement=self._px(36))
        self.list.pack(fill="both", expand=True)
        self.scrollbar = ctk.CTkScrollbar(holder, command=self.list.yview, width=12, fg_color=CARD,
                                          button_color=BORDER, button_hover_color=MUTED)
        self.list.configure(yscrollcommand=self.scrollbar.set)
        self.list.bind("<Configure>", self._list_resized)
        self.list.bind("<MouseWheel>", self._wheel)
        self.list.bind("<ButtonRelease-1>", self._click)
        self.list.bind("<Motion>", self._hover)
        self.list.bind("<Leave>", lambda _e: self._hover(None))
        self._width, self._height, self._bar_shown = 0, 0, False

    def _list_resized(self, event):
        if event.width != self._width:
            self._width = event.width
            self._draw()
        self._update_scrollbar()

    def _wheel(self, event):
        if self._height > self.list.winfo_height():
            self.list.yview_scroll(-2 if event.delta > 0 else 2, "units")
        return "break"

    def _update_scrollbar(self):
        need = self._height > self.list.winfo_height() > 1
        if need and not self._bar_shown:
            self.scrollbar.place(in_=self.list, relx=1.0, rely=0, relheight=1.0, anchor="ne")
        elif not need and self._bar_shown:
            self.scrollbar.place_forget()
            self.list.yview_moveto(0)
        self._bar_shown = need

    # --------------------------------------------------------------- scanning
    def scan(self):
        """Search the PC again in a background thread."""
        if self.scanning:
            return
        self.scanning = True
        self.status.configure(text="Looking for voice notes and recordings on this PC...")
        folders = list(self.app.cfg.get("import_dirs", []))

        def work():
            try:
                found = find_recordings(folders)
            except Exception:                        # never let a scan error kill the dialog
                found = []
            self.results.put(found)

        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            found = self.results.get_nowait()
        except queue.Empty:
            found = None
        try:
            if not self.winfo_exists():
                return
            if found is not None:
                self.scanning = False
                known = {_same_path(r["path"]) for r in found}
                self.records = [r for r in self.extra if _same_path(r["path"]) not in known] + found
                self._refresh_sources()
                self._render()
            self.after(150, self._poll)
        except tk.TclError:
            pass

    def _refresh_sources(self):
        counts = {}
        for record in self.records:
            counts[record["source"]] = counts.get(record["source"], 0) + 1
        self._source_names = {f"{name}  ({n})": name for name, n in sorted(counts.items(), key=lambda kv: -kv[1])}
        if self.source not in counts:
            self.source = ""
        self.source_menu.configure(values=["All sources"] + list(self._source_names))
        self.source_menu.set(next((k for k, v in self._source_names.items() if v == self.source), "All sources"))
        places = len(counts)
        new = sum(_same_path(r["path"]) not in self.imported for r in self.records)
        if self.records:
            self.status.configure(text=f"Found {len(self.records)} recording{'s' if len(self.records) != 1 else ''} "
                                       f"from {places} source{'s' if places != 1 else ''}. "
                                       f"{new} not imported yet. Nothing leaves this PC.")
        else:
            self.status.configure(text="No recordings found in the usual places. Use Browse folder or Add files.")

    # ---------------------------------------------------------------- listing
    def _visible(self):
        words = self.search.get().lower().split()
        today = date.today()
        start = {"Today": today, "This week": today - timedelta(days=today.weekday()),
                 "This month": today.replace(day=1)}.get(self.range)
        floor = datetime.combine(start, datetime.min.time()).timestamp() if start else 0
        out = []
        for record in self.records:
            if self.source and record["source"] != self.source:
                continue
            if record["modified"] < floor:
                continue
            hay = (record["name"] + " " + record["source"]).lower()
            if all(w in hay for w in words):
                out.append(record)
        return out

    def _render(self):
        """Work out which recordings match the search and filters, then draw them."""
        self._search_job = None
        self._shown = self._visible()
        self._draw()
        self._update_count()

    def _draw(self):
        """Draw the column titles and one row per recording."""
        canvas, head, px = self.list, self.head, self._px
        try:
            canvas.delete("all")
            head.delete("all")
        except tk.TclError:
            return
        width = self._width
        if width <= 1:
            return                                    # not laid out yet; drawn again when it is
        columns = self._columns(width)
        small, body = self._font(self.app.f_small), self._font(self.app.f_body)
        bold = self._font(self.app.f_small, "bold")
        for (text, _w), (x, _cw) in zip(self.COLUMNS, columns):
            head.create_text(x, px(15), anchor="w", text=text, font=bold, fill=self._c(MUTED))

        rows = self._rows = self._shown[:self.limit]
        height = self._row_height = px(36)
        self._hover_row = canvas.create_rectangle(0, -height, width, 0, fill=self._c(PAGE), width=0)
        self._ticks = {}
        if not self._shown:
            text = "Searching..." if self.scanning else (
                "Nothing matches the search and filters." if self.records else
                "No recordings found yet.\nUse “Browse folder...” to point at a folder,\nor “Add files...” to pick "
                "recordings yourself.")
            canvas.create_text(width // 2, px(90), text=text, font=body, fill=self._c(MUTED), justify="center")
        for i, record in enumerate(rows):
            middle = i * height + height // 2
            key = _same_path(record["path"])
            self._ticks[key] = self._draw_tick(key, middle)
            cells = (self._fit(record["name"], body, columns[0][1] - px(14)), record["source"],
                     format_when(record["modified"]), format_duration(record["duration"]) or "–",
                     format_size(record["size"]), "Imported" if key in self.imported else "")
            for n, (text, (x, w)) in enumerate(zip(cells, columns)):
                if text:
                    color = INK if n == 0 else (GREEN if n == 5 else MUTED)
                    canvas.create_text(x, middle, anchor="w", font=body if n == 0 else small, fill=self._c(color),
                                       text=text if n == 0 else self._fit(text, small, w - px(8)))
            canvas.create_line(px(4), (i + 1) * height - 1, width - px(18), (i + 1) * height - 1,
                               fill=self._c(BORDER))
        bottom = len(rows) * height
        if len(self._shown) > len(rows):
            hidden = len(self._shown) - len(rows)
            canvas.create_text(width // 2, bottom + height // 2, font=small, fill=self._c(ACCENT),
                               text=f"Show {min(self.PAGE_SIZE, hidden)} more ({hidden} hidden)")
            bottom += height
        self._height = bottom
        canvas.configure(scrollregion=(0, 0, width, max(1, bottom)))
        self._update_scrollbar()

    def _draw_tick(self, key, middle):
        """Draw (or redraw) the tick box of one row and return the canvas item."""
        on = key in self.selected
        image = self._tick_box(on)
        if image:
            return self.list.create_image(self._px(10), middle, anchor="w", image=image)
        size = self._px(18)
        return self.list.create_rectangle(self._px(10), middle - size // 2, self._px(10) + size, middle + size // 2,
                                          outline=self._c(MUTED), fill=self._c(ACCENT if on else CARD))

    def _row_at(self, event):
        return int(self.list.canvasy(event.y) // max(1, getattr(self, "_row_height", 1)))

    def _hover(self, event):
        """Tint the row under the mouse."""
        try:
            row = self._row_at(event) if event is not None else -1
            inside = 0 <= row < len(self._rows) + (len(self._shown) > len(self._rows))
            top = row * self._row_height if inside else -self._row_height
            self.list.coords(self._hover_row, 0, top, self._width, top + self._row_height - 1)
            self.list.configure(cursor="hand2" if inside else "")
        except (tk.TclError, AttributeError):
            pass

    def _click(self, event):
        """Clicking anywhere on a row ticks or unticks it."""
        row = self._row_at(event)
        rows = getattr(self, "_rows", [])
        if 0 <= row < len(rows):
            self._toggle(_same_path(rows[row]["path"]))
        elif row == len(rows) and len(self._shown) > len(rows):
            self.limit += self.PAGE_SIZE
            self._draw()

    def _toggle(self, key, on=None):
        """Tick, untick or flip one recording and update its box in place."""
        on = key not in self.selected if on is None else on
        (self.selected.add if on else self.selected.discard)(key)
        item = getattr(self, "_ticks", {}).get(key)
        if item:
            middle = self.list.bbox(item)
            self.list.delete(item)
            self._ticks[key] = self._draw_tick(key, (middle[1] + middle[3]) // 2)
        self._update_count()

    def _update_count(self):
        n = len(self.selected)
        shown = len(getattr(self, "_shown", []))
        self.count.configure(text=f"{n} selected  ·  {shown} listed" if shown else "")
        self.go.configure(text=f"Import {n} recording{'s' if n != 1 else ''}" if n else "Import",
                          state="normal" if n else "disabled")

    def _select(self, on):
        """Tick or untick everything that matches the current search and filters."""
        for record in self._visible():
            (self.selected.add if on else self.selected.discard)(_same_path(record["path"]))
        self._draw()
        self._update_count()

    def _search_typed(self, _event=None):
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(220, self._reset_and_render)

    def _reset_and_render(self):
        self.limit = self.PAGE_SIZE
        self._render()

    def _set_source(self, label):
        self.source = getattr(self, "_source_names", {}).get(label, "")
        self._reset_and_render()

    def _set_range(self, value):
        self.range = value
        self._reset_and_render()

    # ---------------------------------------------------------------- actions
    def _browse(self):
        folder = filedialog.askdirectory(parent=self, title="Folder with recordings",
                                         initialdir=self.app.cfg.get("last_dir") or os.path.expanduser("~"))
        if not folder:
            return
        folder = os.path.normpath(folder)
        folders = self.app.cfg.setdefault("import_dirs", [])
        if _same_path(folder) not in {_same_path(f) for f in folders}:
            folders.append(folder)
            self.app._save_prefs()
        self.source = ""
        self.scan()
        self._render()

    def _add_files(self):
        patterns = " ".join("*" + ext for ext in EXTENSIONS)
        paths = filedialog.askopenfilenames(parent=self, title="Add recordings",
                                            initialdir=self.app.cfg.get("last_dir") or os.path.expanduser("~"),
                                            filetypes=[("Audio and video", patterns), ("All files", "*.*")])
        have = {_same_path(r["path"]) for r in self.records}
        for path in paths:
            record = _record(path, "Added by you")
            if not record:
                continue
            record.pop("_cloud", None)
            record["duration"] = probe_duration(record["path"])
            key = _same_path(record["path"])
            if key not in have:
                self.extra.insert(0, record)
                self.records.insert(0, record)
                have.add(key)
            self.selected.add(key)
        if paths:
            self._refresh_sources()
            self._reset_and_render()

    def _import(self):
        paths = [r["path"] for r in self.records if _same_path(r["path"]) in self.selected]
        if not paths:
            return
        imported = self.app.data.setdefault("imported", [])
        for path in paths:
            if _same_path(path) not in self.imported:
                imported.append(path)
                self.imported.add(_same_path(path))
        self.app.save_data()
        self._close()
        self.on_import(paths)

    def _close(self):
        self._safe(self.destroy)
