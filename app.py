"""Gist Flow - voice dictation for every app, plus file transcription.

Hold the hotkey (Ctrl + Win by default), speak, release: the words are typed
wherever your cursor is. Everything runs on this PC with faster-whisper; no
audio is uploaded and no API key is needed.

Also transcribes audio/video files (WhatsApp voice notes, MP4...) and copies
the transcript, ready-wrapped with a key-points request, for pasting into Claude.
"""
import collections
import json
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import date, datetime, timedelta
from tkinter import filedialog, messagebox

import customtkinter as ctk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:  # drag-and-drop is a nice-to-have
    TkinterDnD = None

__version__ = "0.1.0"

FROZEN = getattr(sys, "frozen", False)           # True when running as Gist Flow.exe
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
RECORDINGS_DIR = os.path.join(os.path.expanduser("~"), "Documents", "Gist Flow")
# Settings, history, dictionary and notes live with the user's files, so rebuilding or
# moving the program never loses them.
DATA_DIR = os.path.join(RECORDINGS_DIR, "Settings")
os.makedirs(DATA_DIR, exist_ok=True)
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DATA_PATH = os.path.join(DATA_DIR, "data.json")
ICON_PATH = os.path.join(DATA_DIR, "gistflow.ico")
LOGO_PATH = os.path.join(DATA_DIR, "gistflow.png")
CLAUDE_URL = "https://claude.ai/new"
INSTANCE_PORT = 47631
RATE = 16000

# File-transcription presets, measured on a 2-core laptop CPU (no GPU), 90 s clip:
#   Fast ~6x real time, Balanced ~2.3x, Best ~1.2x.
SPEEDS = {
    "Fast": dict(model="small", beam_size=1, batched=True),
    "Balanced": dict(model="medium", beam_size=1, batched=True),
    "Best": dict(model="medium", beam_size=5, batched=False),
}
# Open-source Whisper-family models. Bigger = more accurate and slower; each downloads once.
MODELS = {
    "Tiny  (fastest, rough)": "tiny",
    "Base  (fast)": "base",
    "Small  (recommended)": "small",
    "Medium  (accurate)": "medium",
    "Distil Large v3  (English, very accurate)": "distil-large-v3",
    "Large v3 Turbo  (very accurate)": "large-v3-turbo",
    "Large v3  (most accurate, slowest)": "large-v3",
}
DEFAULT_MODEL = "Small  (recommended)"
FILE_MODEL_AUTO = "Follow the Speed buttons"
MODEL_SIZES = {"tiny": "75 MB", "base": "145 MB", "small": "480 MB", "medium": "1.5 GB",
               "distil-large-v3": "1.5 GB", "large-v3-turbo": "1.6 GB", "large-v3": "3 GB"}
HOTKEYS = {"Ctrl + Win": {"ctrl", "win"}, "Right Ctrl": {"rctrl"}, "F9": {"f9"}}
LANGUAGES = {
    "English": "en", "Auto-detect": None, "Yoruba": "yo", "Igbo": "ig", "Hausa": "ha",
    "French": "fr", "Spanish": "es", "Portuguese": "pt", "German": "de", "Arabic": "ar",
}
MEDIA_EXT = (".mp4 .m4a .mp3 .wav .ogg .opus .aac .flac .webm .mkv .mov .wma .amr .3gp .avi .mpeg").split()
MEDIA_TYPES = [("Audio / video", " ".join("*" + e for e in MEDIA_EXT)), ("All files", "*.*")]
STYLES = ["Formal", "Casual", "Very casual"]
MAX_DICTATION = 20 * 60          # seconds; stop and transcribe at 20 minutes
SPOKEN = [(r"(?i)[,.]?\s*\bnew paragraph\b[,.]?\s*", "\n\n"), (r"(?i)[,.]?\s*\bnew line\b[,.]?\s*", "\n")]
FILLERS = re.compile(r"(?i)(?:,\s*)?\b(?:um+|uh+|erm+|uhm+|hmm+)\b[,.]?\s*")

CLAUDE_PROMPT = (
    "Below {what} of a recording (automatic speech recognition, so some words may be misheard; "
    "read them sensibly from context). Please give me:\n"
    "1. A two- or three-sentence summary of what it is about.\n"
    "2. The key points, as bullets.\n"
    "3. Action items or requests (who should do what), if any.\n"
    "4. Anything unclear or worth double-checking.\n"
    "If any part is not in English, translate it.\n\n{body}"
)

try:                                   # optional AI features (bring your own key); the app works without
    import ai
except Exception:                      # pragma: no cover - missing optional dependency
    ai = None
import importer
import projects
import voice_commands
from theme import *  # noqa: F401,F403  (colour names: INK, ACCENT, CARD, ...)


# --------------------------------------------------------------------------- helpers

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def stamp(seconds):
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def when(iso):
    """A saved timestamp for people: 'Today 08:45', 'Yesterday 15:00', '13 Dec 09:20'."""
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return iso[:16].replace("T", " ")
    days = (date.today() - t.date()).days
    day = "Today" if days == 0 else "Yesterday" if days == 1 else \
        f"{t.day} {t:%b}" + ("" if t.year == date.today().year else f" {t.year}")
    return f"{day} {t:%H:%M}"


class Cancelled(Exception):
    """The user pressed Stop or Clear while a file was being read."""


def load_audio(path, rate=RATE, should_stop=None):
    """Decode any audio/video file to 16 kHz mono float32.

    `should_stop` is polled between frames so a long file can be abandoned at once."""
    import av
    import numpy as np

    chunks = []
    with av.open(path) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        for frame in container.decode(audio=0):
            if should_stop and should_stop():
                raise Cancelled()
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        raise ValueError("no audio stream found")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def release_memory():
    """Collect garbage and hand freed pages back to Windows, so the figure in Task Manager drops."""
    import gc

    gc.collect()
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
        kernel32.SetProcessWorkingSetSize(kernel32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except Exception:
        pass


def open_in_explorer(path):
    if os.path.isfile(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif os.path.isdir(path):
        os.startfile(path)


def make_icon(size=256):
    """Gist Flow logo: a pine tile, a spoken wave in paper white, and an amber full stop.

    Speech in, a finished sentence out. Bump LOGO_VERSION in theme.py when this changes.
    """
    from PIL import Image, ImageDraw

    n = 1024                                    # draw big, then shrink for smooth edges
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((44, 44, n - 44, n - 44), 212, fill=LOGO_TILE + (255,))
    heights = (250, 520, 370, 200)              # the spoken wave
    w, gap, dot, mid = 96, 60, 124, 512
    x = (n - (len(heights) * (w + gap) + dot)) // 2
    for h in heights:
        d.rounded_rectangle((x, mid - h // 2, x + w, mid + h // 2), w // 2, fill=LOGO_MARK + (255,))
        x += w + gap
    base = mid + max(heights) // 2              # ...and the full stop, on the baseline
    d.ellipse((x, base - dot, x + dot, base), fill=LOGO_DOT + (255,))
    return img.resize((size, size), Image.LANCZOS)


def polish(text, cfg, data):
    """Clean a dictation: fillers, spoken commands, dictionary fixes, snippets, style."""
    text = " ".join(text.split())
    if cfg.get("remove_fillers", True):
        text = " ".join(FILLERS.sub(" ", text).split())
    for entry in data.get("dictionary", []):
        if "=>" in entry:
            heard, right = (p.strip() for p in entry.split("=>", 1))
            if heard:
                text = re.sub(rf"(?i)\b{re.escape(heard)}\b", lambda _m: right, text)
    bare = re.sub(r"[^\w\s]", "", text).strip().lower()
    for snip in data.get("snippets", []):
        trig = snip["trigger"].strip()
        if not trig:
            continue
        if bare == re.sub(r"[^\w\s]", "", trig).lower():
            return snip["text"]
        text = re.sub(rf"(?i)\b{re.escape(trig)}\b[.,]?", lambda _m: snip["text"], text)
    for pattern, out in SPOKEN:                      # "new line", "new paragraph"
        text = re.sub(pattern, out, text)
    text = "\n".join(l[:1].upper() + l[1:] if l else l for l in text.split("\n")).strip(" ")
    style = cfg.get("style", "Formal")
    if style != "Formal" and text.endswith(".") and not text.endswith(".."):
        text = text[:-1]
    if style == "Very casual":
        text = text.lower()
    return text


# --------------------------------------------------------------------------- recorder

class Recorder:
    """Records the default microphone at 16 kHz mono."""

    def __init__(self):
        self.frames, self.stream, self.level, self.started = [], None, 0.0, 0.0
        self.device = None      # None = Windows default microphone

    def start(self):
        import sounddevice as sd

        self.frames, self.level = [], 0.0

        def callback(indata, _frames, _time, _status):
            self.frames.append(indata.copy())
            self.level = float(abs(indata).max())

        try:
            self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=callback,
                                         device=self.device)
        except Exception:
            if self.device is None:
                raise
            self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=callback)
        self.stream.start()
        self.started = time.time()

    def elapsed(self):
        return time.time() - self.started if self.stream else 0.0

    def stop_array(self):
        import numpy as np

        if not self.stream:
            return None
        self.stream.stop()
        self.stream.close()
        self.stream = None
        if not self.frames:
            return None
        return np.concatenate(self.frames).reshape(-1)

    def stop_file(self):
        import soundfile as sf

        audio = self.stop_array()
        if audio is None:
            return None
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
        path = os.path.join(RECORDINGS_DIR, datetime.now().strftime("Recording %Y-%m-%d %H.%M.%S.wav"))
        sf.write(path, audio, RATE)
        return path


# --------------------------------------------------------------------------- meeting recorder

class MeetingRecorder:
    """Records a whole meeting straight to an MP3 file: your microphone plus, optionally, the
    computer's own sound (the other people on a Teams/Zoom/WhatsApp call). Written to disk as it
    goes, so a long meeting does not fill the memory and nothing is lost if the app closes."""

    def __init__(self):
        self.active, self.level, self.started = False, 0.0, 0.0
        self.path, self.error, self.system_ok = None, None, False
        self._stop, self._thread = threading.Event(), None

    def elapsed(self):
        return time.time() - self.started if self.active else 0.0

    def start(self, include_system=True, device=None):
        folder = os.path.join(RECORDINGS_DIR, "Meetings")
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, datetime.now().strftime("Meeting %Y-%m-%d %H.%M.%S.mp3"))
        self._stop.clear()
        self.error, self.system_ok, self.level = None, False, 0.0
        self.active, self.started = True, time.time()
        self._thread = threading.Thread(target=self._run, args=(include_system, device), daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(15)
        self.active = False
        if self.path and os.path.exists(self.path) and os.path.getsize(self.path) > 2000:
            return self.path
        return None

    def _system_audio(self, buf, lock):
        """Capture what the speakers play (WASAPI loopback) into buf."""
        try:
            import ctypes
            import numpy as np
            if "soundcard" in sys.modules:      # the library only sets COM up for the thread that imports it
                ctypes.windll.ole32.CoInitializeEx(None, 0)
            import soundcard as sc

            speaker = sc.default_speaker()
            loop = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            with loop.recorder(samplerate=RATE, channels=1) as rec:
                self.system_ok = True
                while not self._stop.is_set():
                    data = rec.record(numframes=RATE // 4).reshape(-1).astype(np.float32)
                    with lock:
                        buf.append(data)
                        while len(buf) > 12:        # never lag more than ~3 s behind the microphone
                            buf.popleft()
        except Exception:
            self.system_ok = False

    def _run(self, include_system, device):
        import numpy as np
        import sounddevice as sd
        import soundfile as sf

        mic_q, sys_buf, lock = queue.Queue(), collections.deque(), threading.Lock()
        if include_system:
            threading.Thread(target=self._system_audio, args=(sys_buf, lock), daemon=True).start()

        def callback(indata, _frames, _time, _status):
            mic_q.put(indata.copy().reshape(-1))

        try:
            try:
                stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=callback,
                                        device=device)
            except Exception:
                if device is None:
                    raise
                stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", callback=callback)
            stream.start()
        except Exception as e:
            self.error, self.active = f"Could not open the microphone: {e}", False
            return
        pending = np.zeros(0, dtype=np.float32)
        try:
            with sf.SoundFile(self.path, "w", samplerate=RATE, channels=1, format="MP3") as f:
                while not self._stop.is_set() or not mic_q.empty():
                    try:
                        mic = mic_q.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    with lock:
                        while sys_buf and len(pending) < len(mic):
                            pending = np.concatenate([pending, sys_buf.popleft()])
                    other, pending = pending[:len(mic)], pending[len(mic):]
                    if len(other) < len(mic):
                        other = np.pad(other, (0, len(mic) - len(other)))
                    mix = np.clip(mic + other, -1.0, 1.0)
                    f.write(mix)
                    self.level = float(np.abs(mix).max())
        except Exception as e:
            self.error = f"Recording stopped: {e}"
        finally:
            stream.stop()
            stream.close()
            self.active = False


# --------------------------------------------------------------------------- global hotkey

class Hotkey:
    """Global shortcuts:

    hold the shortcut            push to talk (release to finish)
    shortcut + Space             hands-free, press the shortcut again to finish
    double-tap the shortcut      hands-free as well
    Esc                          cancel
    Alt + Shift + Z              paste the last transcript again
    """

    def __init__(self, emit, required):
        self.emit, self.required = emit, set(required)
        self.pressed, self.state, self.last, self.released = set(), "idle", 0.0, False
        self.t0 = self.latch_t = 0.0
        self.listener = None

    @staticmethod
    def tokens(key):
        from pynput.keyboard import Key

        if key in (Key.ctrl, Key.ctrl_l):
            return {"ctrl"}
        if key == Key.ctrl_r:
            return {"ctrl", "rctrl"}
        if key in (Key.cmd, Key.cmd_l, Key.cmd_r):
            return {"win"}
        if key in (Key.alt, Key.alt_l, Key.alt_r, Key.alt_gr):
            return {"alt"}
        if key in (Key.shift, Key.shift_l, Key.shift_r):
            return {"shift"}
        if key == Key.f9:
            return {"f9"}
        if key == Key.space:
            return {"space"}
        if key == Key.esc:
            return {"esc"}
        if getattr(key, "vk", None) == 90:
            return {"z"}
        return {str(key)}

    def start(self):
        from pynput import keyboard

        self.listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.listener.daemon = True
        self.listener.start()

    def reset(self):
        self.state = "idle"

    def latch(self):
        """Hands-free started from the bar (a mouse click)."""
        self.state, self.released, self.latch_t = "latch", True, time.time()

    def _press(self, key):
        now = time.time()
        if now - self.last > 5:      # a held key repeats, so a long gap means nothing is held
            self.pressed.clear()
        self.last = now
        if key in self.pressed:
            return
        self.pressed.add(key)
        req, tk_ = self.required, self.tokens(key)
        have = set().union(*(self.tokens(k) for k in self.pressed))
        combo = req <= have and all(self.tokens(k) & req for k in self.pressed)
        if self.state == "idle":
            if combo:
                self.state, self.t0 = "hold", now
                self.emit("start")
            elif have == {"alt", "shift", "z"}:
                self.emit("paste_last")
        elif self.state == "hold":
            if not tk_ & req:
                if "space" in tk_:
                    self.state, self.released, self.latch_t = "latch", False, now
                    self.emit("latch")
                elif "alt" in tk_ and "alt" not in req:       # shortcut + Alt = quick note
                    self.emit("note")
                elif "esc" in tk_ or now - self.t0 < 1.0:   # Esc, or a real shortcut like Ctrl+Win+D
                    self.state = "idle"
                    self.emit("cancel")
        elif self.state == "tapwait":
            if combo:                                       # second tap = hands-free
                self.state, self.released, self.latch_t = "latch", False, now
                self.emit("latch")
        elif self.state == "latch":
            if "esc" in tk_:
                self.state = "idle"
                self.emit("cancel")
            elif self.released and combo:
                self.state = "idle"
                self.emit("cancel" if now - self.latch_t < 0.5 else "stop")

    def _release(self, key):
        self.pressed.discard(key)
        now = self.last = time.time()
        if self.state == "hold" and self.tokens(key) & self.required:
            if now - self.t0 < 0.5:
                self.state = "tapwait"
                self.emit("tap")
            else:
                self.state = "idle"
                self.emit("stop")
        elif self.state == "latch" and not any(self.tokens(k) & self.required for k in self.pressed):
            self.released = True


# --------------------------------------------------------------------------- floating bar

class Pill(tk.Toplevel):
    """The bar at the bottom centre of the screen: resting, listening, hands-free, transcribing."""

    KEY = "#010203"   # transparent colour; clicks pass through it
    BG, LINE, TEXT, DIM = BAR_BG, BAR_LINE, BAR_TEXT, BAR_DIM

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-transparentcolor", self.KEY)
        self.configure(bg=self.KEY)
        try:
            import ctypes
            self.s = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
        except Exception:
            self.s = 1.0
        s = self.s
        self.w, self.h = int(440 * s), int(84 * s)
        self.canvas = tk.Canvas(self, width=self.w, height=self.h, bg=self.KEY, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Button-3>", self._menu)
        self.mode, self.msg, self.until = "idle", "", 0.0
        self.visible_idle, self.snooze_until, self.hover = True, 0.0, False
        self.levels = collections.deque([0.0] * 22, maxlen=22)
        self.smooth = 0.0
        self.zones = {}
        import tkinter.font as tkfont
        fonts = pick_fonts(tkfont.families(self))
        self.f_text = (fonts["ui_bold"][0], -int(15 * s), fonts["ui_bold"][1])
        self.f_small = (fonts["ui"][0], -int(13 * s), fonts["ui"][1])
        self.place_bottom_centre()
        self.after(50, self._no_focus)
        self.draw()

    def place_bottom_centre(self):
        left, right, bottom = 0, self.winfo_screenwidth(), self.winfo_screenheight()
        try:  # the work area excludes the taskbar
            import ctypes
            from ctypes import wintypes
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                left, right, bottom = rect.left, rect.right, rect.bottom
        except Exception:
            pass
        self.geometry(f"{self.w}x{self.h}+{(left + right - self.w) // 2}+{bottom - self.h - int(6 * self.s)}")

    def _no_focus(self):
        """Keep the bar from ever taking keyboard focus away from the app being dictated into."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.GetAncestor.restype = ctypes.c_void_p
            user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            hwnd = user32.GetAncestor(self.winfo_id(), 2)            # GA_ROOT
            style = user32.GetWindowLongW(hwnd, -20)                 # GWL_EXSTYLE
            if not style & 0x08000000:                               # WS_EX_NOACTIVATE
                user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x00000080)
        except Exception:
            pass

    def set(self, mode, msg="", seconds=0.0):
        self.mode, self.msg = mode, msg
        self.until = time.time() + seconds if seconds else 0.0
        self.attributes("-topmost", True)
        self.lift()
        self.draw()
        self._no_focus()

    # ------------------------------------------------------------- drawing
    def _body(self, pw, ph, fill=None, outline=None):
        """A rounded bar, centred, sitting on the bottom edge. Returns its box."""
        c, s = self.canvas, self.s
        fill, outline = fill or self.BG, outline or self.LINE
        x0, x1 = (self.w - pw * s) / 2, (self.w + pw * s) / 2
        y1 = self.h - 4 * s
        y0 = y1 - ph * s
        for inset, color in ((0, outline), (max(1, int(1.5 * s)), fill)):
            a, b, d, e = x0 + inset, y0 + inset, x1 - inset, y1 - inset
            r = (e - b) / 2
            c.create_oval(a, b, a + 2 * r, e, fill=color, outline=color)
            c.create_oval(d - 2 * r, b, d, e, fill=color, outline=color)
            c.create_rectangle(a + r, b, d - r, e, fill=color, outline=color)
        return x0, y0, x1, y1

    def _bars(self, xa, xb, mid, color=BAR_TEXT):
        s, n = self.s, len(self.levels)
        step = (xb - xa) / n
        for i, lv in enumerate(self.levels):
            bh = (2.5 + 17 * lv) * s
            x = xa + i * step + step / 2
            self.canvas.create_rectangle(x - 1.6 * s, mid - bh, x + 1.6 * s, mid + bh, fill=color, outline=color)

    def tick(self, level=0.0):
        """Called ~16 times a second by the app."""
        px, py = self.winfo_pointerxy()
        cx, bottom = self.winfo_rootx() + self.w / 2, self.winfo_rooty() + self.h
        reach = (170 if self.hover else 46) * self.s
        tall = (52 if self.hover else 26) * self.s
        self.hover = abs(px - cx) < reach and bottom - tall < py <= bottom
        self.draw(level)
        self.ticks = getattr(self, "ticks", 0) + 1
        if self.ticks % 30 == 0:
            self._no_focus()

    def draw(self, level=0.0):
        import math

        c, s = self.canvas, self.s
        c.delete("all")
        self.zones = {}
        if self.until and time.time() > self.until:
            self.mode, self.until = "idle", 0.0
        mode = self.mode
        if mode == "idle" and self.app.meeting.active:
            self.attributes("-alpha", 0.97)
            x0, y0, x1, y1 = self._body(300, 46)
            mid = (y0 + y1) / 2
            if int(time.time() * 1.5) % 2:
                c.create_oval(x0 + 18 * s, mid - 5 * s, x0 + 28 * s, mid + 5 * s, fill=BAR_RED, outline=BAR_RED)
            c.create_text(x0 + 38 * s, mid, anchor="w", fill=self.TEXT, font=self.f_small,
                          text=f"Recording meeting   {stamp(self.app.meeting.elapsed())}")
            r = 14 * s
            bx = x1 - 26 * s
            c.create_oval(bx - r, mid - r, bx + r, mid + r, fill=BAR_RED, outline=BAR_RED)
            c.create_rectangle(bx - 4.5 * s, mid - 4.5 * s, bx + 4.5 * s, mid + 4.5 * s, fill="white", outline="white")
            self.zones = {"meeting_stop": (bx - r - 6 * s, bx + r + 6 * s)}
            return
        if mode == "idle":
            if not self.visible_idle or time.time() < self.snooze_until:
                return
            if self.hover:
                self.attributes("-alpha", 0.97)
                x0, y0, x1, y1 = self._body(330, 40)
                c.create_text((x0 + x1) / 2, (y0 + y1) / 2, fill=self.TEXT, font=self.f_small,
                              text=f"Click or hold  {self.app.hotkey_name}  to dictate")
            else:
                self.attributes("-alpha", 0.8)
                x0, y0, x1, y1 = self._body(78, 18)
                mid = (y0 + y1) / 2
                for i in range(7):
                    x = x0 + 16 * s + i * 7 * s
                    dot = BAR_NOTE if i == 6 else self.DIM          # the logo's full stop
                    c.create_rectangle(x, mid - 1.5 * s, x + 2.5 * s, mid + 1.5 * s, fill=dot, outline=dot)
            return
        self.attributes("-alpha", 0.97)
        if mode in ("rec", "latch"):
            self.smooth = max(min(1.0, level * 2.6), self.smooth * 0.6)
            self.levels.append(self.smooth * random.uniform(0.55, 1.0))
            if mode == "rec" and self.app.note_mode:
                x0, y0, x1, y1 = self._body(310, 56)
                c.create_text(x0 + 26 * s, (y0 + y1) / 2, text="Quick note", anchor="w", fill=BAR_NOTE,
                              font=self.f_text)
                self._bars(x0 + 120 * s, x1 - 28 * s, (y0 + y1) / 2)
            elif mode == "rec":
                x0, y0, x1, y1 = self._body(230, 56)
                self._bars(x0 + 30 * s, x1 - 30 * s, (y0 + y1) / 2)
            else:
                x0, y0, x1, y1 = self._body(320, 60)
                mid, r = (y0 + y1) / 2, 19 * s
                ax, bx = x0 + 32 * s, x1 - 32 * s
                c.create_oval(ax - r, mid - r, ax + r, mid + r, fill=BAR_BUTTON, outline=BAR_BUTTON)
                d = 6.5 * s
                for dx in (-1, 1):
                    c.create_line(ax - d, mid - d * dx, ax + d, mid + d * dx, fill=BAR_TEXT, width=max(2, int(2.2 * s)))
                c.create_oval(bx - r, mid - r, bx + r, mid + r, fill=BAR_RED, outline=BAR_RED)
                c.create_rectangle(bx - 6 * s, mid - 6 * s, bx + 6 * s, mid + 6 * s, fill="white", outline="white")
                self._bars(ax + r + 14 * s, bx - r - 14 * s, mid)
                self.zones = {"cancel": (ax - r - 6 * s, ax + r + 6 * s), "stop": (bx - r - 6 * s, bx + r + 6 * s)}
        elif mode == "busy":
            x0, y0, x1, y1 = self._body(230, 56)
            mid, phase = (y0 + y1) / 2, time.time() * 6
            for i in range(3):
                dy = math.sin(phase - i * 0.9) * 4 * s
                x = x0 + 36 * s + i * 13 * s
                c.create_oval(x - 3.5 * s, mid + dy - 3.5 * s, x + 3.5 * s, mid + dy + 3.5 * s,
                              fill=self.TEXT, outline=self.TEXT)
            c.create_text(x0 + 84 * s, mid, text=self.msg, fill=self.TEXT, anchor="w", font=self.f_text)
        else:
            color = {"ok": BAR_OK, "warn": BAR_WARN}.get(mode, self.TEXT)
            x0, y0, x1, y1 = self._body(max(190, 60 + 9 * len(self.msg)), 52)
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=self.msg, fill=color, font=self.f_text)

    # ------------------------------------------------------------- mouse
    def _click(self, event):
        if self.mode == "latch":
            for name, (a, b) in self.zones.items():
                if a <= event.x <= b:
                    self.app.events.put(("hk", "cancel" if name == "cancel" else "stop_click"))
                    return
        elif self.mode == "idle" and self.app.meeting.active:
            a, b = self.zones.get("meeting_stop", (0, 0))
            if a <= event.x <= b:
                self.app.events.put(("meeting",))
        elif self.mode == "idle":
            self.app.events.put(("hk", "click_start"))

    def _menu(self, event):
        if self.mode != "idle":
            return
        if self.app.meeting.active and not self.hover:
            pass
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="Open Gist Flow", command=lambda: self.app.events.put(("show",)))
        m.add_command(label="Paste last transcript   (Alt+Shift+Z)",
                      command=lambda: self.app.events.put(("hk", "paste_last")))
        m.add_command(label="Stop meeting recording" if self.app.meeting.active else "Record a meeting",
                      command=lambda: self.app.events.put(("meeting",)))
        m.add_separator()
        m.add_command(label="Hide for 1 hour", command=lambda: setattr(self, "snooze_until", time.time() + 3600))
        m.tk_popup(event.x_root, event.y_root)


# --------------------------------------------------------------------------- file job

class Job:
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        self.state = "Waiting"   # Waiting | Working | Done | Failed | Stopped
        self.pct, self.detail, self.lines = 0.0, "", []
        self.txt_path = os.path.splitext(path)[0] + ".txt"
        self.row = None

    def text(self, timestamps=True):
        if timestamps:
            return "\n".join(self.lines)
        return "\n".join(l.split("] ", 1)[-1] for l in self.lines)


# --------------------------------------------------------------------------- app

BaseTk = ctk.CTk
if TkinterDnD is not None:
    class BaseTk(ctk.CTk, TkinterDnD.DnDWrapper):  # noqa: F811 - adds drop support to CTk
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.TkdndVersion = TkinterDnD._require(self)


class App(BaseTk):
    # Sidebar and pages, in order: (page name, sidebar label, icon name, method that builds the page).
    # Adding a page is one line here. Icon names are listed in theme.ICON_NAMES.
    NAV = [
        ("Home", "Home", "home", "_page_home"),
        ("Files", "Meetings & files", "mic", "_page_files"),
        ("Notes", "Notes", "note", "_page_notes"),
        ("Projects", "Projects", "projects", "_page_projects"),
        ("Calendar", "Calendar", "calendar", "_page_calendar"),
        ("Dictionary", "Dictionary", "book", "_page_dictionary"),
        ("Snippets", "Snippets", "bolt", "_page_snippets"),
        ("Settings", "Settings", "sliders", "_page_settings"),
    ]

    def __init__(self, background=True):
        self.cfg = load_json(CONFIG_PATH, {})
        self.data = load_json(DATA_PATH, {})
        self.data.setdefault("history", [])
        self.data.setdefault("dictionary", [])
        self.data.setdefault("snippets", [])
        if ai:
            ai.configure(self.cfg)
        ctk.set_appearance_mode(self.cfg.get("appearance", "Light"))
        super().__init__(fg_color=PAGE)
        self.title("Gist Flow")
        self.geometry("1180x760")
        self.minsize(1000, 660)

        self.events = queue.Queue()
        self.models = {}
        self.model_used = {}                         # model name -> when it was last needed
        self.model_lock = threading.Lock()
        self.jobs, self.selected, self.shown = [], None, 0
        self.worker = None
        self.cancel = threading.Event()
        self.meeting = MeetingRecorder()  # whole-meeting recordings, saved as MP3
        self.mic = Recorder()            # dictation
        self.dictating = False
        self.note_mode = False
        self.processing = False
        self.tray = None

        import tkinter.font as tkfont
        self.fonts = pick_fonts(tkfont.families(self))      # role -> (family, weight), see theme.FONT_CHOICES
        self._icons = {}

        def font(role, size):
            family, weight = self.fonts[role]
            return ctk.CTkFont(family, size, weight)

        self.f_title = font("display", 30)       # page titles (serif)
        self.f_logo = font("display", 20)
        self.f_sub = font("display", 19)         # headings inside a sheet (serif)
        self.f_note_title = font("display", 27)
        self.f_big = font("figure", 34)          # figures (lining numerals, light)
        self.f_head = font("ui_bold", 14)        # names, button labels
        self.f_nav_on = font("ui_bold", 13)
        self.f_body = font("ui", 13)
        self.f_note = font("ui", 15)
        self.f_small = font("ui", 12)
        self.f_key = font("ui_bold", 12)
        self.f_label = font("ui_bold", 11)       # small capital section labels
        self.f_mono = font("mono", 12)           # times and syntax hints

        self.lang_var = tk.StringVar(value=self.cfg.get("language", "English"))
        self.hotkey_name = self.cfg.get("hotkey", "Ctrl + Win")
        if self.hotkey_name not in HOTKEYS:
            self.hotkey_name = "Ctrl + Win"

        self.pages, self.nav = {}, {}
        self._build_sidebar()
        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(side="left", fill="both", expand=True, padx=32, pady=(28, 24))
        for name, _label, _icon, builder in self.NAV:
            frame = ctk.CTkFrame(self.container, fg_color="transparent")
            self.pages[name] = frame
            getattr(self, builder)(frame)
        self.show_page("Home")
        self._enable_drop()

        self.pill = Pill(self, self)
        self.pill.visible_idle = self.cfg.get("show_pill", True)
        self.hotkey = Hotkey(lambda what: self.events.put(("hk", what)), HOTKEYS[self.hotkey_name])
        if background:
            try:
                self.hotkey.start()
            except Exception as e:
                messagebox.showwarning("Hotkey", f"The dictation hotkey could not be registered:\n{e}")
            self._start_tray()
            threading.Thread(target=self._preload, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(250, self._set_icon)
        self.after(1500, self._set_icon)
        self.after(60, self._pump)
        self._refresh_files()

    # ================================================================= chrome
    def _set_icon(self):
        """Give the window, taskbar button and Alt+Tab entry the Gist Flow icon."""
        try:
            marker = os.path.splitext(ICON_PATH)[0] + ".version"   # which logo design the saved files hold
            try:
                with open(marker, encoding="utf-8") as f:
                    saved = f.read().strip()
            except OSError:
                saved = ""
            if saved != LOGO_VERSION or not os.path.exists(ICON_PATH) or not os.path.exists(LOGO_PATH):
                make_icon().save(ICON_PATH, sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
                make_icon(512).save(LOGO_PATH)
                with open(marker, "w", encoding="utf-8") as f:
                    f.write(LOGO_VERSION)
            self.iconbitmap(default=ICON_PATH)
            self.iconbitmap(ICON_PATH)
            import ctypes
            user32 = ctypes.windll.user32
            user32.LoadImageW.restype = ctypes.c_void_p
            user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            user32.GetParent.restype = ctypes.c_void_p
            hwnd = user32.GetParent(self.winfo_id())
            for which, size in ((1, 256), (0, 32)):      # ICON_BIG, ICON_SMALL
                icon = user32.LoadImageW(None, ICON_PATH, 1, size, size, 0x0010)   # IMAGE_ICON, LR_LOADFROMFILE
                if icon:
                    user32.SendMessageW(hwnd, 0x0080, which, icon)                 # WM_SETICON
        except Exception:
            pass

    def _build_sidebar(self):
        side = ctk.CTkFrame(self, width=236, corner_radius=0, fg_color=SIDEBAR)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=BORDER).pack(side="left", fill="y")
        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill="x", padx=20, pady=(24, 20))
        try:
            self.logo_img = ctk.CTkImage(make_icon(128), size=(30, 30))
            ctk.CTkLabel(brand, text="", image=self.logo_img).pack(side="left")
        except Exception:
            pass
        ctk.CTkLabel(brand, text="Gist Flow", font=self.f_logo, text_color=INK).pack(side="left", padx=10)
        self.nav_icon = {}
        for name, label, icon, _builder in self.NAV:
            b = ctk.CTkButton(side, text="  " + label, image=self._icon(icon, 18, MUTED), compound="left",
                              anchor="w", height=36, font=self.f_body, fg_color="transparent", text_color=INK,
                              hover_color=FAINT, corner_radius=RADIUS,
                              command=lambda n=name: self.show_page(n))
            b.pack(fill="x", padx=12, pady=1)
            self.nav[name] = b
            self.nav_icon[name] = icon

        tip = ctk.CTkFrame(side, fg_color="transparent")
        tip.pack(side="bottom", fill="x", padx=20, pady=(0, 20))
        self._rule(tip).pack(fill="x", pady=(0, 14))
        self._section(tip, "Shortcuts").pack(fill="x")
        self.tip_rows = ctk.CTkFrame(tip, fg_color="transparent")
        self.tip_rows.pack(fill="x", pady=(6, 0))
        self.tip_label = ctk.CTkLabel(tip, text="", font=self.f_small, text_color=MUTED, justify="left",
                                      anchor="w", wraplength=194)
        self.tip_label.pack(fill="x", pady=(10, 0))
        self._update_tip()

    def _update_tip(self):
        hk = self.hotkey_name
        for w in self.tip_rows.winfo_children():
            w.destroy()
        for what, keys in (("Dictate", f"Hold {hk}"), ("Hands-free", f"{hk} + Space"),
                           ("Note / command", f"{hk} + Alt"), ("Cancel", "Esc"), ("Paste last", "Alt + Shift + Z")):
            row = ctk.CTkFrame(self.tip_rows, fg_color="transparent")
            row.pack(fill="x")
            ctk.CTkLabel(row, text=what, font=self.f_small, text_color=MUTED, height=22).pack(side="left")
            ctk.CTkLabel(row, text=keys, font=self.f_key, text_color=INK, height=22).pack(side="right")
        self.tip_label.configure(text="Release and the text is typed where your cursor is. "
                                      "A double-tap also starts hands-free.")

    def show_page(self, name):
        for n, frame in self.pages.items():
            frame.pack_forget()
            if n in self.nav:
                self.nav[n].configure(fg_color="transparent", font=self.f_body,
                                      image=self._icon(self.nav_icon[n], 18, MUTED))
        self.pages[name].pack(fill="both", expand=True)
        if name in self.nav:
            self.nav[name].configure(fg_color=NAV_ACTIVE, font=self.f_nav_on,
                                     image=self._icon(self.nav_icon[name], 18, ACCENT))
        if name == "Home":
            self._render_home()
        elif name == "Calendar":
            self._cal_render()
        elif name == "Notes":
            self._notes_render_list()
        elif name == "Projects":
            self.projects_page.refresh()

    # ----------------------------------------------------------------- Projects, voice commands, import
    def _page_projects(self, page):
        self.projects_page = projects.ProjectsPage(self, page)

    def _voice_command(self, text):
        """Try spoken text as a command ("add task ...", "mark ... done"). Returns the confirmation, or None."""
        try:
            command = voice_commands.parse(text)
            if not command:
                return None
            message = voice_commands.apply(self.data, command)
        except Exception as e:                       # a parser bug must never lose what was said
            print("voice command failed:", e)
            return None
        self.save_data()
        changed = voice_commands.affects(command)
        if "projects" in changed and self.pages["Projects"].winfo_ismapped():
            self.projects_page.refresh()
        if "calendar" in changed and self.pages["Calendar"].winfo_ismapped():
            self._cal_render()
        if "notes" in changed:
            self._notes_render_list()
        return message

    def _voice_help(self):
        messagebox.showinfo("Voice commands", f"Hold {self.hotkey_name} + Alt and say, for example:\n\n"
                            + "\n".join("  " + line for line in voice_commands.HELP)
                            + "\n\nAnything that is not a command is saved as a quick note.")

    def _import_recordings(self):
        importer.ImportDialog(self, lambda paths: (self.show_page("Files"), self._add(list(paths))))

    def save_data(self):
        """Write history, notes, projects and the rest to disk. Feature modules call this."""
        save_json(DATA_PATH, self.data)

    # ----------------------------------------------------------------- building blocks
    # Everything on screen is made from these, so pages (and feature modules) look alike.
    def _icon(self, name, size=18, color=None):
        """A line icon (see theme.ICON_NAMES) as a CTkImage. `color` is a (light, dark) pair or one hex."""
        color = color or INK
        pair = (color, color) if isinstance(color, str) else tuple(color)
        key = (name, size, pair)
        if key not in self._icons:
            self._icons[key] = ctk.CTkImage(light_image=icon_image(name, size * 4, pair[0]),
                                            dark_image=icon_image(name, size * 4, pair[1]), size=(size, size))
        return self._icons[key]

    def _button(self, parent, text, cmd, style, kw):
        icon, icon_color = kw.pop("icon", None), kw.pop("icon_color", None)
        opts = dict(text=text, command=cmd, corner_radius=RADIUS, **style)
        opts.update(kw)
        if icon:
            opts.setdefault("image", self._icon(icon, 16, icon_color or opts.get("text_color") or INK))
            opts.setdefault("compound", "left")
        return ctk.CTkButton(parent, **opts)

    def _card(self, parent, **kw):
        """A sheet: the surface for things you read or write (editor, transcript, month)."""
        opts = dict(fg_color=CARD, corner_radius=RADIUS_CARD, border_width=1, border_color=BORDER)
        opts.update(kw)
        return ctk.CTkFrame(parent, **opts)

    def _ghost(self, parent, text, cmd, **kw):
        """Secondary action: outlined. Extra keywords: icon="name", icon_color=pair."""
        return self._button(parent, text, cmd, dict(
            height=34, font=self.f_body, fg_color="transparent", border_width=1, border_color=BORDER,
            text_color=INK, hover_color=FAINT), kw)

    def _primary(self, parent, text, cmd, **kw):
        """The one main action of a view: filled with the accent."""
        return self._button(parent, text, cmd, dict(
            height=36, font=self.f_head, fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ON_ACCENT,
            text_color_disabled=ON_ACCENT), kw)

    def _danger(self, parent, text, cmd, **kw):
        """Recording and destructive actions: filled red."""
        return self._button(parent, text, cmd, dict(
            height=36, font=self.f_head, fg_color=RED, hover_color=RED_HOVER, text_color=ON_ACCENT), kw)

    def _quiet(self, parent, text, cmd, **kw):
        """Tertiary action: plain text that fills on hover (Copy, Remove, Clear...)."""
        return self._button(parent, text, cmd, dict(
            height=28, width=60, font=self.f_small, fg_color="transparent", text_color=MUTED,
            hover_color=FAINT), kw)

    def _title(self, parent, text, sub):
        ctk.CTkLabel(parent, text=text, font=self.f_title, text_color=INK, anchor="w").pack(fill="x")
        ctk.CTkLabel(parent, text=sub, font=self.f_body, text_color=MUTED, anchor="w",
                     justify="left").pack(fill="x", pady=(4, 24))

    def _section(self, parent, text, **kw):
        """A small capital label that names a group. Not packed."""
        opts = dict(text=text.upper(), font=self.f_label, text_color=MUTED, anchor="w", height=20)
        opts.update(kw)
        return ctk.CTkLabel(parent, **opts)

    def _rule(self, parent, vertical=False):
        """A hairline. Not packed."""
        size = dict(width=1, height=2) if vertical else dict(height=1, width=2)
        return ctk.CTkFrame(parent, fg_color=BORDER, corner_radius=0, border_width=0, **size)

    def _field(self, parent, **kw):
        """A single-line text field."""
        opts = dict(height=36, font=self.f_body, fg_color=CARD, border_color=BORDER, border_width=1,
                    corner_radius=RADIUS, text_color=INK, placeholder_text_color=MUTED)
        opts.update(kw)
        return ctk.CTkEntry(parent, **opts)

    def _textbox(self, parent, **kw):
        """A multi-line text area (borderless by default; pass border_width=1 for a field)."""
        opts = dict(font=self.f_body, wrap="word", fg_color="transparent", text_color=INK, corner_radius=RADIUS,
                    border_color=BORDER, scrollbar_button_color=BORDER, scrollbar_button_hover_color=MUTED)
        opts.update(kw)
        return ctk.CTkTextbox(parent, **opts)

    def _dropdown(self, parent, values, **kw):
        opts = dict(values=values, width=170, height=32, font=self.f_body, dropdown_font=self.f_body,
                    corner_radius=RADIUS, fg_color=FAINT, button_color=FAINT, button_hover_color=BORDER,
                    text_color=INK, dropdown_fg_color=CARD, dropdown_hover_color=FAINT, dropdown_text_color=INK)
        opts.update(kw)
        return ctk.CTkOptionMenu(parent, **opts)

    def _switch(self, parent, **kw):
        opts = dict(text="", width=44, font=self.f_small, text_color=INK, progress_color=ACCENT,
                    fg_color=("#cbc4b5", "#4a463e"), button_color=("#3d3a34", "#efeae0"),
                    button_hover_color=("#1d1b18", "#ffffff"))
        opts.update(kw)
        return ctk.CTkSwitch(parent, **opts)

    def _scroller(self, parent, **kw):
        """A scrolling list that sits straight on the page (no box)."""
        opts = dict(fg_color="transparent", corner_radius=0, scrollbar_button_color=BORDER,
                    scrollbar_button_hover_color=MUTED)
        opts.update(kw)
        box = ctk.CTkScrollableFrame(parent, **opts)
        try:
            box._scrollbar.configure(height=0)      # otherwise the scrollbar forces a 200 px minimum

            def tidy(_e=None):                      # show the scrollbar only when there is something to scroll
                def apply():
                    try:
                        if box._parent_canvas.yview() == (0.0, 1.0):
                            box._scrollbar.grid_remove()
                        else:
                            box._scrollbar.grid()
                    except Exception:
                        pass
                box.after(30, apply)
            box.bind("<Configure>", tidy, add="+")
            box._parent_canvas.bind("<Configure>", tidy, add="+")
        except Exception:
            pass
        return box

    def _empty(self, parent, icon, title, hint=""):
        """An empty state: icon, one line saying what is missing, one line saying what to do. Not packed."""
        box = ctk.CTkFrame(parent, fg_color="transparent")
        ctk.CTkLabel(box, text="", image=self._icon(icon, 26, MUTED)).pack(pady=(0, 8))
        ctk.CTkLabel(box, text=title, font=self.f_head, text_color=INK).pack()
        if hint:
            ctk.CTkLabel(box, text=hint, font=self.f_small, text_color=MUTED, justify="center").pack(pady=(2, 0))
        return box

    # ================================================================= Home
    def _page_home(self, page):
        self.home_title = ctk.CTkLabel(page, text="", font=self.f_title, text_color=INK, anchor="w")
        self.home_title.pack(fill="x")
        self.home_sub = ctk.CTkLabel(page, text="", font=self.f_body, text_color=MUTED, anchor="w")
        self.home_sub.pack(fill="x", pady=(4, 24))

        # The figures: one ruled strip, not four boxes.
        self._rule(page).pack(fill="x")
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.pack(fill="x")
        self.stat_labels = {}
        for i, (key, label) in enumerate((("words", "words dictated"), ("wpm", "words per minute"),
                                          ("streak", "day streak"), ("saved", "typing time saved"))):
            stats.grid_columnconfigure(i * 2, weight=1, uniform="stat")
            cell = ctk.CTkFrame(stats, fg_color="transparent")
            cell.grid(row=0, column=i * 2, sticky="nsew", padx=(0 if i == 0 else 24, 0), pady=(14, 16))
            num = ctk.CTkLabel(cell, text="0", font=self.f_big, text_color=INK, anchor="w", height=44)
            num.pack(fill="x")
            ctk.CTkLabel(cell, text=label, font=self.f_small, text_color=MUTED, anchor="w",
                         height=18).pack(fill="x")
            if i < 3:
                self._rule(stats, vertical=True).grid(row=0, column=i * 2 + 1, sticky="ns", pady=16)
            self.stat_labels[key] = num
        self._rule(page).pack(fill="x")

        self._section(page, "Try it here").pack(fill="x", pady=(24, 6))
        self.try_box = self._textbox(page, height=68, fg_color=CARD, border_width=1, border_spacing=6)
        self.try_box.pack(fill="x")

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.pack(fill="x", pady=(24, 4))
        self._section(head, "History").pack(side="left")
        self._quiet(head, "Clear history", self._clear_history, width=100).pack(side="right")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_a: self._render_home())
        search = self._field(head, width=240, height=30, font=self.f_small,
                             placeholder_text="Search your dictations")
        search.pack(side="right", padx=8)
        search.bind("<KeyRelease>", lambda _e: self.search_var.set(search.get()))
        self._rule(page).pack(fill="x", pady=(4, 0))
        self.history_box = self._scroller(page)
        self.history_box.pack(fill="both", expand=True)

    def _render_home(self):
        hk = self.hotkey_name
        self.home_title.configure(text=f"Hold {hk} and speak")
        self.home_sub.configure(text="Works in any app: WhatsApp, Word, your browser, email. "
                                     "Release the keys and the text is typed for you.")
        hist = self.data["history"]
        words = sum(h["words"] for h in hist)
        secs = sum(h["secs"] for h in hist)
        days = {h["t"][:10] for h in hist}
        streak, d = 0, date.today()
        if d.isoformat() not in days:
            d -= timedelta(days=1)
        while d.isoformat() in days:
            streak, d = streak + 1, d - timedelta(days=1)
        saved = max(0.0, words / 40 * 60 - secs)   # versus typing at 40 words per minute
        self.stat_labels["words"].configure(text=f"{words:,}")
        self.stat_labels["wpm"].configure(text=f"{words / secs * 60:.0f}" if secs > 1 else "0")
        self.stat_labels["streak"].configure(text=str(streak))
        self.stat_labels["saved"].configure(text=f"{saved / 60:.0f} min")

        for w in self.history_box.winfo_children():
            w.destroy()
        if not hist:
            self._empty(self.history_box, "wave", "Nothing dictated yet",
                        f"Click into the box above, hold {hk} and say something.").pack(pady=36)
            return
        last_day = None
        needle = self.search_var.get().strip().lower()
        shown = [h for h in hist if needle in h["text"].lower()] if needle else hist
        if not shown:
            self._empty(self.history_box, "search", "No dictation matches that search").pack(pady=36)
        for h in reversed(shown[-40:]):
            day = h["t"][:10]
            if day != last_day:
                label = "Today" if day == date.today().isoformat() else \
                    datetime.fromisoformat(day).strftime("%A, %d %B")
                self._section(self.history_box, label, text_color=INK).pack(
                    fill="x", padx=2, pady=(12 if last_day is None else 20, 2))
                last_day = day
            row = ctk.CTkFrame(self.history_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            ctk.CTkLabel(row, text=h["t"][11:16], font=self.f_mono, text_color=MUTED,
                         width=52, anchor="nw").pack(side="left", padx=(2, 8), pady=(7, 4), anchor="n")
            self._quiet(row, "Copy", lambda t=h["text"]: self._copy(t), width=56, height=26).pack(
                side="right", padx=(8, 2), anchor="n", pady=4)
            ctk.CTkLabel(row, text=h["text"], font=self.f_body, text_color=INK, anchor="w", justify="left",
                         wraplength=640).pack(side="left", fill="x", expand=True, pady=4)

    def _clear_history(self):
        if self.data["history"] and messagebox.askyesno("Clear history", "Delete all saved dictations?"):
            self.data["history"] = []
            save_json(DATA_PATH, self.data)
            self._render_home()

    # ================================================================= Files
    def _page_files(self, page):
        self._title(page, "Meetings & files", "Record a meeting: the audio is saved as its own MP3 file, then "
                                              "transcribed. Or drag in voice notes and videos.")
        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 20))
        self.rec_btn = self._danger(bar, "Record meeting", self._toggle_meeting, icon="record", width=164)
        self.rec_btn.pack(side="left")
        self._ghost(bar, "Import recordings", self._import_recordings, icon="upload", width=170,
                    height=36).pack(side="left", padx=(0, 8))
        self._ghost(bar, "Add files", self._pick_files, icon="plus", width=112, height=36).pack(
            side="left", padx=(8, 0))
        self.rec_info = ctk.CTkLabel(bar, text="", font=self.f_small, text_color=MUTED)
        self.rec_info.pack(side="left", padx=12)
        self._dropdown(bar, list(LANGUAGES), variable=self.lang_var, width=124, height=34,
                       command=lambda _v: self._save_prefs()).pack(side="right")
        self.speed = ctk.CTkSegmentedButton(bar, values=list(SPEEDS), font=self.f_body, height=34,
                                            corner_radius=RADIUS, fg_color=FAINT, unselected_color=FAINT,
                                            unselected_hover_color=BORDER, selected_color=(CARD[0], "#4a463e"),
                                            selected_hover_color=(CARD[0], "#4a463e"), text_color=INK,
                                            command=lambda _v: self._save_prefs())
        self.speed.set(self.cfg.get("speed", "Balanced"))
        self.speed.pack(side="right", padx=8)
        ctk.CTkLabel(bar, text="Speed", font=self.f_small, text_color=MUTED).pack(side="right", padx=(0, 2))

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.pack(fill="x", pady=(0, 4))
        self._section(head, "Queue").pack(side="left")
        self.stop_btn = self._quiet(head, "Stop", self._cancel, text_color=RED, width=52)
        self._quiet(head, "Clear all", self._clear_all, width=80).pack(side="right")
        q = self._card(page)
        q.pack(fill="x")
        self.queue_box = self._scroller(q, height=114)
        self.queue_box.pack(fill="x", padx=6, pady=6)
        self.drop_hint = ctk.CTkLabel(self.queue_box, height=84, font=self.f_small, text_color=MUTED,
                                      image=self._icon("upload", 22, MUTED), compound="top",
                                      text="Drop audio or video files here\nMP4, M4A, MP3, OGG, WAV and more")

        self.status = ctk.CTkLabel(page, text="", font=self.f_small, text_color=MUTED, anchor="w")
        self.status.pack(fill="x", pady=(10, 4))
        self.progress = ctk.CTkProgressBar(page, height=4, corner_radius=2, fg_color=BORDER, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.pack(fill="x")

        t = self._card(page)
        t.pack(fill="both", expand=True, pady=(20, 0))
        head = ctk.CTkFrame(t, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(14, 10))
        self.t_title = ctk.CTkLabel(head, text="Transcript", font=self.f_head, text_color=INK)
        self.t_title.pack(side="left")
        self.t_meta = ctk.CTkLabel(head, text="", font=self.f_small, text_color=MUTED)
        self.t_meta.pack(side="left", padx=12)
        self.ts_var = tk.BooleanVar(value=self.cfg.get("timestamps", True))
        self._switch(head, text="Timestamps", width=120, text_color=MUTED, variable=self.ts_var,
                     command=self._on_timestamps).pack(side="right")
        self._rule(t).pack(fill="x", padx=1)
        actions = ctk.CTkFrame(t, fg_color="transparent")
        actions.pack(side="bottom", fill="x", padx=20, pady=14)
        self._rule(t).pack(side="bottom", fill="x", padx=1)
        self.claude_btn = self._primary(actions, "Copy for Claude", self._copy_for_claude, width=170,
                                        icon="arrow_right", compound="right")
        self.claude_btn.pack(side="left")
        self.copy_btn = self._ghost(actions, "Copy text", self._copy_text, height=36, width=100)
        self.copy_btn.pack(side="left", padx=(8, 0))
        self.sum_btn = self._ghost(actions, "Summarise with AI", self._summarise_job, icon="spark", height=36)
        self.sum_btn.pack(side="left", padx=(8, 0))
        self.all_btn = self._ghost(actions, "Copy all files for Claude",
                                   lambda: self._copy_for_claude(all_jobs=True), height=36)
        self.file_btn = self._quiet(actions, "Show .txt file", self._show_file, icon="folder", height=36,
                                    width=130, font=self.f_body)
        self.file_btn.pack(side="right")
        self.text = self._textbox(t, border_spacing=10)
        self.text.pack(fill="both", expand=True, padx=10, pady=4)

    def _enable_drop(self):
        if TkinterDnD is None:
            return
        try:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_drop)
        except Exception:
            pass

    def _make_row(self, job):
        row = ctk.CTkFrame(self.queue_box, fg_color="transparent", corner_radius=RADIUS, cursor="hand2")
        row.pack(fill="x", pady=1)
        name = ctk.CTkLabel(row, text=job.name, font=self.f_body, text_color=INK, anchor="w", cursor="hand2")
        name.pack(side="left", padx=(10, 8), pady=4)
        state = ctk.CTkLabel(row, text="", font=self.f_small, text_color=MUTED, width=170, anchor="e")
        state.pack(side="right", padx=(8, 10))
        bar = ctk.CTkProgressBar(row, width=140, height=4, corner_radius=2, fg_color=BORDER,
                                 progress_color=ACCENT)
        bar.pack(side="right")
        for w in (row, name, state):
            w.bind("<Button-1>", lambda _e, j=job: self._select(j))
        job.row = (row, name, state, bar)

    def _update_row(self, job):
        if not job.row:
            return
        row, _name, state, bar = job.row
        colors = {"Done": GREEN, "Failed": RED, "Stopped": MUTED}
        label = job.state if job.state != "Working" else f"{job.pct:.0f}%  {job.detail}"
        state.configure(text=label, text_color=colors.get(job.state, ACCENT if job.state == "Working" else MUTED))
        bar.set(job.pct / 100)
        row.configure(fg_color=(ACCENT_SOFT if job is self.selected else "transparent"))

    def _select(self, job):
        self.selected = job
        for j in self.jobs:
            self._update_row(j)
        self._show_transcript()
        self._refresh_files()

    def _meta(self, job):
        return f"{sum(len(l.split()) - 1 for l in job.lines):,} words" if job.lines else job.state.lower()

    def _show_transcript(self):
        job = self.selected
        self.text.delete("1.0", "end")
        if not job:
            self.t_title.configure(text="Transcript")
            self.t_meta.configure(text="")
            return
        self.t_title.configure(text=job.name)
        self.t_meta.configure(text=self._meta(job))
        lines = list(job.lines)
        self.shown = len(lines)
        ts = self.ts_var.get()
        self.text.insert("1.0", "\n".join(l if ts else l.split("] ", 1)[-1] for l in lines))
        if job.state == "Working":
            self.text.see("end")

    def _refresh_files(self):
        if self.jobs:
            self.drop_hint.pack_forget()
        else:
            self.drop_hint.pack(fill="x", pady=4)
        running = self.worker is not None and self.worker.is_alive()
        if running:
            self.stop_btn.pack(side="right", padx=(0, 8))
        else:
            self.stop_btn.pack_forget()
        if len([j for j in self.jobs if j.lines]) > 1:
            self.all_btn.pack(side="left", padx=(10, 0))
        else:
            self.all_btn.pack_forget()
        ok = "normal" if (self.selected and self.selected.lines) else "disabled"
        self.claude_btn.configure(state=ok, fg_color=ACCENT if ok == "normal" else ACCENT_OFF)
        self.copy_btn.configure(state=ok)
        self.sum_btn.configure(state=ok)
        self.file_btn.configure(state="normal" if (self.selected and os.path.exists(self.selected.txt_path))
                                else "disabled")
        if not running and not self.jobs:
            self._status("Add files, drag them in, or record to start.", 0)

    def _status(self, text, pct=None):
        self.status.configure(text=text)
        if pct is not None:
            self.progress.set(max(0.0, min(1.0, pct / 100)))

    def _on_timestamps(self):
        self._save_prefs()
        self._show_transcript()

    def _pick_files(self):
        files = filedialog.askopenfilenames(title="Choose recordings", filetypes=MEDIA_TYPES,
                                            initialdir=self.cfg.get("last_dir") or os.path.expanduser("~/Downloads"))
        if files:
            self.cfg["last_dir"] = os.path.dirname(files[0])
            self._add(files)

    def _on_drop(self, event):
        files = [f for f in self.tk.splitlist(event.data) if os.path.isfile(f)]
        media = [f for f in files if os.path.splitext(f)[1].lower() in MEDIA_EXT] or files
        if media:
            self.show_page("Files")
            self._add(media)

    def _add(self, files):
        active = {j.path for j in self.jobs if j.state in ("Waiting", "Working")}
        new = []
        for f in files:
            f = os.path.normpath(f)
            if f in active:
                continue
            job = Job(f)
            self.jobs.append(job)
            self._make_row(job)
            self._update_row(job)
            new.append(job)
        if new:
            if not (self.worker and self.worker.is_alive()) or not self.selected:
                self._select(new[0])
            self._start_worker()
        self._refresh_files()

    def _toggle_meeting(self):
        """Start or stop a meeting recording. Stopping saves the MP3 and transcribes it."""
        if self.meeting.active:
            path = self.meeting.stop()
            self._rec_button(False)
            self.rec_info.configure(text="")
            if path:
                self.last_meeting = path
                self.pill.set("ok", "✓  Meeting saved", 2.5)
                self.show_page("Files")
                self._add([path])
                self.rec_info.configure(text=f"Saved: {os.path.basename(path)}")
            else:
                self.pill.set("warn", "Nothing was recorded", 2.5)
            return
        self.meeting.start(self.cfg.get("meeting_system", True), self.cfg.get("microphone") or None)
        self._rec_button(True)
        self.pill.set("idle")

    def _rec_button(self, recording):
        self.rec_btn.configure(text="Stop and save" if recording else "Record meeting",
                               image=self._icon("stop" if recording else "record", 16, ON_ACCENT))

    def _on_meeting(self):
        self._toggle_meeting()

    def _cancel(self):
        """Stop transcribing now.

        The speech engine cannot be interrupted in the middle of a batch, so the worker is told to
        stop and then let go: the queue is marked stopped straight away and the old thread exits
        quietly on its own at its next check, without touching the list again."""
        self.cancel.set()
        self.worker = None
        for j in self.jobs:
            if j.state in ("Waiting", "Working"):
                j.state, j.detail = "Stopped", ""
                self._update_row(j)
        self._status("Stopped.", 0)
        self._refresh_files()

    def _clear_all(self):
        """Empty the queue. Anything still being read or transcribed is stopped first.
        Transcripts already saved as .txt files stay on disk."""
        if any(j.state in ("Waiting", "Working") for j in self.jobs):
            self._cancel()
        for j in self.jobs:
            if j.row:
                j.row[0].destroy()
        self.jobs = []
        self.selected = None
        self._show_transcript()
        self._refresh_files()

    def _copy(self, text, note="Copied."):
        import pyperclip

        pyperclip.copy(text)
        self._status(note)

    def _copy_text(self):
        if self.selected and self.selected.lines:
            self._copy(self.selected.text(self.ts_var.get()), "Transcript copied.")

    def _copy_for_claude(self, all_jobs=False):
        jobs = [j for j in self.jobs if j.lines] if all_jobs else [self.selected]
        jobs = [j for j in jobs if j and j.lines]
        if not jobs:
            return
        body = "\n\n".join(f'<transcript file="{j.name}">\n{j.text(True)}\n</transcript>' for j in jobs)
        what = "are transcripts" if len(jobs) > 1 else "is the transcript"
        self._copy(CLAUDE_PROMPT.format(what=what, body=body), "Copied. In Claude, press Ctrl+V then Enter.")
        webbrowser.open(CLAUDE_URL)

    def _show_file(self):
        if self.selected and os.path.exists(self.selected.txt_path):
            open_in_explorer(self.selected.txt_path)

    # ----------------------------------------------------------------- AI (optional, user's own key)
    def _ai_ready(self):
        """True when an AI key is saved; otherwise explain and take the user to Settings."""
        if ai and ai.has_key():
            return True
        messagebox.showinfo("AI summaries", "Add your Claude or Gemini API key in Settings, under AI, to use "
                                            "summaries.\n\nTranscription and dictation work without it.")
        self.show_page("Settings")
        return False

    def _summarise_job(self):
        job = self.selected
        if job and job.lines and self._ai_ready():
            kind = "meeting" if job.name.lower().startswith("meeting") else "voice_note"
            self._ai_window(job.text(False), job.name, kind,
                            save_path=os.path.splitext(job.path)[0] + ".summary.md")

    def _summarise_note(self):
        text = self._note_text()
        if text.strip() and self._ai_ready():
            self._ai_window(text, self.note_title.get().strip() or "Note", "note")

    def _ai_window(self, text, title, kind, save_path=None):
        """Stream a summary of `text` into its own window. The request runs on a worker thread."""
        win = ctk.CTkToplevel(self, fg_color=PAGE)
        win.title(f"Summary: {title}")
        win.geometry("760x640")
        win.after(250, lambda: (win.lift(), win.focus_force()))
        try:
            win.after(300, lambda: win.iconbitmap(ICON_PATH))
        except Exception:
            pass
        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(head, text=title, font=self.f_head, text_color=INK, anchor="w").pack(side="left")
        status = ctk.CTkLabel(head, text="Reading and thinking...", font=self.f_small, text_color=MUTED)
        status.pack(side="right")
        foot = ctk.CTkFrame(win, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=24, pady=16)
        box = self._textbox(win, font=self.f_note if hasattr(self, "f_note") else self.f_body, wrap="word")
        box.pack(fill="both", expand=True, padx=24)
        state = {"win": win, "box": box, "status": status, "text": "", "title": title, "source": text,
                 "save_path": save_path, "done": False}
        copy = self._primary(foot, "Copy", lambda: self._copy(state["text"]), icon="copy", width=100)
        note = self._ghost(foot, "Save as note", lambda: self._ai_to_note(state), icon="note", width=140)
        tasks = self._ghost(foot, "Add action items to Projects", lambda: self._ai_tasks(state), icon="projects")
        state["buttons"] = (copy, note, tasks)
        for b in state["buttons"]:
            b.configure(state="disabled")
        copy.pack(side="left")
        note.pack(side="left", padx=8)
        if hasattr(self, "projects_page"):
            tasks.pack(side="left")
        self._ai_run(state, lambda on_delta: ai.summarize(text, kind=kind, on_delta=on_delta, title=title))
        return state

    def _ai_run(self, state, call):
        def work():
            try:
                result = call(lambda chunk: self.events.put(("ai_delta", state, chunk)))
                self.events.put(("ai_done", state, result, None))
            except Exception as e:
                self.events.put(("ai_done", state, "", getattr(e, "message", None) or f"{type(e).__name__}: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _on_ai_delta(self, state, chunk):
        if state["win"].winfo_exists():
            state["status"].configure(text="Writing...")
            state["box"].insert("end", chunk)
            state["box"].see("end")

    def _on_ai_done(self, state, result, error):
        if not state["win"].winfo_exists():
            return
        box = state["box"]
        box.delete("1.0", "end")                     # replace streamed text with the final, complete answer
        if error:
            state["status"].configure(text="Could not finish", text_color=RED)
            box.insert("1.0", error)
            return
        state.update(text=result, done=True)
        box.insert("1.0", result)
        saved = ""
        if state["save_path"]:
            try:
                with open(state["save_path"], "w", encoding="utf-8") as f:
                    f.write(f"# {state['title']}\n\n{result}\n")
                saved = "  Saved next to the recording."
            except OSError:
                pass
        state["status"].configure(text="Done." + saved, text_color=GREEN)
        for b in state["buttons"]:
            b.configure(state="normal")

    def _ai_to_note(self, state):
        self._note_new()
        self.note_title.insert(0, f"Summary: {state['title']}"[:80])
        self.note_body.insert("1.0", state["text"])
        self._note_changed()
        self._note_save()
        self._notes_render_list()
        state["status"].configure(text="Saved to Notes.", text_color=GREEN)

    def _ai_tasks(self, state):
        """Ask the AI for the action items in the source text and add them to Projects."""
        state["status"].configure(text="Finding action items...", text_color=MUTED)
        names = [p["name"] for p in projects.ensure(self.data)]

        def work():
            try:
                found = ai.extract_tasks(state["source"], today=date.today(), projects=names)
                self.events.put(("ai_tasks", state, found, None))
            except Exception as e:
                self.events.put(("ai_tasks", state, [], getattr(e, "message", None) or f"{type(e).__name__}: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _on_ai_tasks(self, state, found, error):
        for t in found:
            projects.add_task(self.data, t["title"], project=t.get("project") or None, due=t.get("due", ""),
                              priority=t.get("priority", "Medium"), assignee=t.get("assignee", ""),
                              notes=f"From: {state['title']}")
        if found:
            self.save_data()
            self.projects_page.refresh()
        if state["win"].winfo_exists():
            if error:
                state["status"].configure(text=error[:90], text_color=RED)
            else:
                n = len(found)
                state["status"].configure(text=f"Added {n} task{'s' if n != 1 else ''} to Projects."
                                          if n else "No action items found.", text_color=GREEN)

    # ----------------------------------------------------------------- file worker
    def _model(self, name, on_download=None):
        """Return the speech model `name`, loading it if needed.

        A model already on disk is loaded without going online. Otherwise faster-whisper asks
        huggingface.co for updates on every load, which adds seconds and fails without internet.
        Only a model that has never been downloaded goes online; `on_download` is called first so
        the interface can say so."""
        from faster_whisper import WhisperModel

        with self.model_lock:
            if name not in self.models:
                kw = dict(device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
                try:
                    self.models[name] = WhisperModel(name, local_files_only=True, **kw)
                except Exception:
                    if on_download:
                        on_download(name)
                    self.models[name] = WhisperModel(name, **kw)
            self.model_used[name] = time.time()
            return self.models[name]

    # A loaded speech model holds 150 MB to 3 GB of memory. Keeping it forever made the idle app
    # sit at a gigabyte or more, so models are released once nothing has needed them for a while
    # and loaded again (a few seconds, from the local cache) the next time they are used.
    FILE_MODEL_IDLE = 20          # seconds after the queue finishes
    DICTATION_MODEL_IDLE = 300    # seconds after the last dictation

    def _free_idle_models(self):
        if not self.models or self.dictating or self.processing:
            return
        if self.worker is not None and self.worker.is_alive():
            return
        now, dictation, freed = time.time(), self._dictation_model_name(), False
        with self.model_lock:
            for name in list(self.models):
                if name == dictation:
                    if self.cfg.get("keep_model", False):
                        continue
                    limit = self.DICTATION_MODEL_IDLE
                else:
                    limit = self.FILE_MODEL_IDLE
                if now - self.model_used.get(name, 0) > limit:
                    del self.models[name]
                    freed = True
        if freed:
            release_memory()

    def _start_worker(self):
        if self.worker and self.worker.is_alive():
            return
        self._save_prefs()
        self.cancel = threading.Event()              # one per worker, so an abandoned worker stays stopped
        preset = dict(SPEEDS[self.speed.get()])
        chosen = MODELS.get(self.cfg.get("file_model", FILE_MODEL_AUTO))
        if chosen:
            preset["model"] = chosen
        self.worker = threading.Thread(target=self._work, daemon=True,
                                       args=(preset, LANGUAGES.get(self.lang_var.get()), self.cancel))
        self.worker.start()
        self._refresh_files()

    def _work(self, preset, language, cancel):
        """Transcribe waiting files one by one. Once `cancel` is set this thread has been let go by
        _cancel(): it must stop at the next check and post nothing more to the interface."""
        from faster_whisper import BatchedInferencePipeline

        put = self.events.put
        try:
            put(("status", f"Loading the {preset['model']} speech model...", 2))
            model = self._model(preset["model"], on_download=lambda n: put((
                "status", f"Downloading the {n} speech model ({MODEL_SIZES.get(n, '')}, one time only)...", 2)))
            if preset["batched"]:
                model = BatchedInferencePipeline(model)
        except Exception as e:
            if not cancel.is_set():
                put(("error", "Speech model", f"{type(e).__name__}: {e}"))
                put(("finished", "Could not load the speech model."))
            return
        while not cancel.is_set():
            job = next((j for j in self.jobs if j.state == "Waiting"), None)
            if not job:
                break
            job.state, job.pct, job.detail, job.lines = "Working", 0.0, "reading...", []
            put(("job", job))
            try:
                audio = load_audio(job.path, should_stop=cancel.is_set)
                total = max(len(audio) / RATE, 1.0)
                kw = dict(language=language, vad_filter=True, beam_size=preset["beam_size"])
                if preset["batched"]:
                    kw["batch_size"] = 8
                if cancel.is_set():
                    return
                job.detail = "listening..."
                put(("job", job))
                segments, _info = model.transcribe(audio, **kw)
                t0 = time.time()
                with open(job.txt_path, "w", encoding="utf-8") as f:
                    for seg in segments:
                        if cancel.is_set():
                            return
                        line = f"[{stamp(seg.start)}] {seg.text.strip()}"
                        job.lines.append(line)
                        f.write(line + "\n")
                        f.flush()
                        frac = min(seg.end / total, 1.0)
                        spent = time.time() - t0
                        left = f"{stamp(spent / frac - spent)} left" if frac > 0.03 else ""
                        job.pct, job.detail = frac * 100, left
                        self.model_used[preset["model"]] = time.time()
                        put(("line", job))
                        put(("status", f"Transcribing {job.name}  ·  {stamp(seg.end)} of {stamp(total)}"
                                       + (f"  ·  about {left}" if left else ""), frac * 100))
                if cancel.is_set():
                    return
                job.state, job.detail, job.pct = "Done", "", 100.0
            except Cancelled:
                return
            except Exception as e:
                if cancel.is_set():
                    return
                job.state, job.detail = "Failed", ""
                put(("error", "Transcription failed", f"{job.name}\n\n{type(e).__name__}: {e}"))
            put(("job", job))
        if cancel.is_set():
            return
        done = sum(j.state == "Done" for j in self.jobs)
        put(("finished", f"Finished. {done} transcript{'s' if done != 1 else ''} saved as .txt next to the original."))

    # ================================================================= Notes
    def _page_notes(self, page):
        if "notes_list" not in self.data:            # first run: carry the old scratchpad over
            self.data["notes_list"] = []
            old = self.data.pop("notes", "").strip()
            if old:
                self.data["notes_list"].append(self._note_dict(old, "Scratchpad"))
        self.note_id = None
        self._title(page, "Notes", f"Your pages. Hold {self.hotkey_name} + Alt anywhere to save a quick note by voice.")
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True)

        left = ctk.CTkFrame(body, fg_color="transparent", width=276)
        left.pack(side="left", fill="y", padx=(0, 20))
        left.pack_propagate(False)
        row = ctk.CTkFrame(left, fg_color="transparent")
        row.pack(fill="x")
        self._primary(row, "New page", lambda: self._note_new(), icon="plus", width=134).pack(side="left")
        self._ghost(row, "Quick note", lambda: self.events.put(("hk", "note_start")), icon="record",
                    icon_color=RED, width=134, height=36).pack(side="right")
        self.note_search = self._field(left, height=34, font=self.f_small, placeholder_text="Search notes")
        self.note_search.pack(fill="x", pady=(12, 8))
        self.note_search.bind("<KeyRelease>", lambda _e: self._notes_render_list())
        self.note_list = self._scroller(left)
        self.note_list.pack(fill="both", expand=True)

        right = self._card(body)
        right.pack(side="left", fill="both", expand=True)
        foot = ctk.CTkFrame(right, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=20, pady=12)
        self._rule(right).pack(side="bottom", fill="x", padx=1)
        self._ghost(foot, "Copy", lambda: self._copy(self._note_text()), icon="copy", width=84).pack(side="left")
        self._ghost(foot, "Copy for Claude", self._notes_to_claude, icon="arrow_right", compound="right",
                    width=150).pack(side="left", padx=8)
        self._ghost(foot, "Summarise", self._summarise_note, icon="spark", width=120).pack(side="left")
        self._quiet(foot, "Delete page", self._note_delete, icon="trash", text_color=RED, width=110, height=34,
                    font=self.f_body).pack(side="right")
        self.note_meta = ctk.CTkLabel(foot, text="", font=self.f_small, text_color=MUTED)
        self.note_meta.pack(side="right", padx=12)
        self.note_title = self._field(right, font=self.f_note_title, border_width=0, fg_color="transparent",
                                      placeholder_text="Untitled", height=50)
        self.note_title.pack(fill="x", padx=20, pady=(18, 0))
        ctk.CTkLabel(right, text="# Heading     ## Sub-heading     - bullet     [ ] to-do     [x] done",
                     font=self.f_mono, text_color=MUTED, anchor="w").pack(fill="x", padx=28)
        self.note_body = self._textbox(right, font=self.f_note, border_spacing=10)
        self.note_body.pack(fill="both", expand=True, padx=16, pady=(6, 4))
        for widget in (self.note_title, self.note_body):
            widget.bind("<KeyRelease>", self._note_changed)
            widget.bind("<<Paste>>", self._note_changed)
        try:
            import tkinter.font as tkfont
            k = self._get_window_scaling()
            tb = self.note_body._textbox
            fam, weight = self.fonts["display"]
            tb.tag_configure("h1", font=tkfont.Font(family=fam, size=-int(27 * k), weight=weight), spacing1=10,
                             spacing3=2)
            tb.tag_configure("h2", font=tkfont.Font(family=fam, size=-int(21 * k), weight=weight), spacing1=8)
            tb.tag_configure("done", overstrike=True)
            self._note_tag_colors()
        except Exception:
            pass
        if self.data["notes_list"]:
            self._note_open(self.data["notes_list"][-1]["id"])
        self._notes_render_list()

    def _note_tag_colors(self):
        """Text-tag colours are plain Tk, so they are set again when the appearance changes."""
        try:
            i = 1 if ctk.get_appearance_mode() == "Dark" else 0
            tb = self.note_body._textbox
            tb.tag_configure("done", foreground=MUTED[i])
            tb.tag_configure("todo", foreground=ACCENT[i])
        except Exception:
            pass

    @staticmethod
    def _note_dict(body="", title="", quick=False):
        now = datetime.now().isoformat(timespec="seconds")
        return {"id": f"n{int(time.time() * 1000)}{random.randint(10, 99)}", "title": title, "body": body,
                "created": now, "updated": now, "quick": quick}

    def _note_get(self, note_id=None):
        note_id = note_id or self.note_id
        return next((n for n in self.data["notes_list"] if n["id"] == note_id), None)

    def _note_text(self):
        return (self.note_title.get().strip() + "\n\n" + self.note_body.get("1.0", "end").strip()).strip()

    def _note_new(self, text="", quick=False, open_it=True):
        self._note_save()
        title = ""
        if quick:
            words = text.split()
            title = " ".join(words[:7]).rstrip(".,") + ("..." if len(words) > 7 else "")
        note = self._note_dict(text, title, quick)
        self.data["notes_list"].append(note)
        save_json(DATA_PATH, self.data)
        if open_it:
            self._note_open(note["id"])
            if not quick:
                self.note_title.focus_set()
        self._notes_render_list()
        return note

    def _note_open(self, note_id):
        if self.note_id and self.note_id != note_id:
            self._note_save()
        note = self._note_get(note_id)
        if not note:
            return
        self.note_id = note_id
        self.note_title.delete(0, "end")
        self.note_title.insert(0, note["title"])
        self.note_body.delete("1.0", "end")
        self.note_body.insert("1.0", note["body"])
        self.note_meta.configure(text="Edited " + when(note["updated"]).lower())
        self._note_style()
        self._notes_render_list()

    def _note_changed(self, _e=None):
        if self.note_id is None:                 # typing with no page open starts one
            note = self._note_dict()
            self.data["notes_list"].append(note)
            self.note_id = note["id"]
        self._note_style()
        if getattr(self, "_notes_job", None):
            self.after_cancel(self._notes_job)
        self._notes_job = self.after(700, lambda: (self._note_save(), self._notes_render_list()))

    def _note_style(self):
        """Light Notion-like formatting: headings and to-dos are styled as you type."""
        try:
            tb = self.note_body._textbox
            for tag in ("h1", "h2", "done", "todo"):
                tb.tag_remove(tag, "1.0", "end")
            for i, line in enumerate(tb.get("1.0", "end").split("\n"), 1):
                text = line.strip()
                tag = "h1" if text.startswith("# ") else "h2" if text.startswith("## ") else \
                      "done" if text.lower().startswith(("[x]", "- [x]")) else \
                      "todo" if text.startswith(("[ ]", "- [ ]")) else None
                if tag:
                    tb.tag_add(tag, f"{i}.0", f"{i}.end")
        except Exception:
            pass

    def _note_save(self):
        note = self._note_get()
        if not note:
            return
        title, body = self.note_title.get().strip(), self.note_body.get("1.0", "end").rstrip("\n")
        if (title, body) != (note["title"], note["body"]):
            note.update(title=title, body=body, updated=datetime.now().isoformat(timespec="seconds"))
            save_json(DATA_PATH, self.data)
            self.note_meta.configure(text="Saved " + note["updated"][11:16])

    def _note_delete(self):
        note = self._note_get()
        if not note or not messagebox.askyesno("Delete page", f"Delete \"{note['title'] or 'Untitled'}\"?"):
            return
        self.data["notes_list"].remove(note)
        save_json(DATA_PATH, self.data)
        self.note_id = None
        self.note_title.delete(0, "end")
        self.note_body.delete("1.0", "end")
        self.note_meta.configure(text="")
        if self.data["notes_list"]:
            self._note_open(self.data["notes_list"][-1]["id"])
        self._notes_render_list()

    def _notes_render_list(self):
        for w in self.note_list.winfo_children():
            w.destroy()
        needle = self.note_search.get().strip().lower()
        notes = [n for n in self.data["notes_list"]
                 if not needle or needle in (n["title"] + " " + n["body"]).lower()]
        if not notes:
            if needle:
                self._empty(self.note_list, "search", "Nothing found").pack(pady=32)
            else:
                self._empty(self.note_list, "note", "No pages yet",
                            "Start one with New page,\nor speak a quick note.").pack(pady=32)
            return
        for n in sorted(notes, key=lambda n: n["updated"], reverse=True)[:80]:
            title = n["title"] or (n["body"].strip().split("\n")[0][:40] if n["body"].strip() else "Untitled")
            sub = ("Quick note  ·  " if n.get("quick") else "") + when(n["updated"])
            item = ctk.CTkFrame(self.note_list, corner_radius=RADIUS, cursor="hand2",
                                fg_color=ACCENT_SOFT if n["id"] == self.note_id else "transparent")
            item.pack(fill="x", pady=1)
            a = ctk.CTkLabel(item, text=title if len(title) <= 31 else title[:30].rstrip(" .") + "…", font=self.f_head, text_color=INK, anchor="w", cursor="hand2",
                             height=22)
            a.pack(fill="x", padx=10, pady=(7, 0))
            b = ctk.CTkLabel(item, text=sub, font=self.f_small, text_color=MUTED, anchor="w", cursor="hand2",
                             height=18)
            b.pack(fill="x", padx=10, pady=(0, 7))
            for w in (item, a, b):
                w.bind("<Button-1>", lambda _e, i=n["id"]: self._note_open(i))

    def _notes_to_claude(self):
        text = self._note_text()
        if text:
            self._copy(text)
            webbrowser.open(CLAUDE_URL)

    # ================================================================= Calendar
    def _page_calendar(self, page):
        import calendar as _cal

        self._calmod = _cal
        self.data.setdefault("events", [])
        today = date.today()
        self.cal_year, self.cal_month, self.cal_day = today.year, today.month, today
        self._title(page, "Calendar", "Your plans and reminders. You get a reminder 10 minutes before a timed event.")
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True)

        # The chosen day: a plain column on the page, next to the month sheet.
        right = ctk.CTkFrame(body, fg_color="transparent", width=312)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self._section(right, "Selected day").pack(fill="x", pady=(14, 0))
        self.cal_day_label = ctk.CTkLabel(right, text="", font=self.f_sub, text_color=INK, anchor="w")
        self.cal_day_label.pack(fill="x", pady=(2, 10))
        self._rule(right).pack(fill="x")
        form = ctk.CTkFrame(right, fg_color="transparent")
        form.pack(side="bottom", fill="x")
        self._section(form, "Add to this day").pack(fill="x", pady=(14, 6))
        self.ev_title = self._field(form, placeholder_text="What is happening?")
        self.ev_title.pack(fill="x")
        self.ev_title.bind("<Return>", lambda _e: self._cal_add())
        row = ctk.CTkFrame(form, fg_color="transparent")
        row.pack(fill="x", pady=(8, 0))
        self.ev_time = self._field(row, width=110, placeholder_text="14:30")
        self.ev_time.pack(side="left")
        self.ev_time.bind("<Return>", lambda _e: self._cal_add())
        self._primary(row, "Add", self._cal_add, width=90).pack(side="right")
        ctk.CTkLabel(form, text="Time is optional (24-hour, e.g. 09:00).", font=self.f_small,
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(6, 0))
        self._rule(right).pack(side="bottom", fill="x")
        self.cal_events = self._scroller(right)
        self.cal_events.pack(fill="both", expand=True)

        left = self._card(body)
        left.pack(side="left", fill="both", expand=True, padx=(0, 24))
        head = ctk.CTkFrame(left, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(14, 10))
        self.cal_title = ctk.CTkLabel(head, text="", font=self.f_sub, text_color=INK)
        self.cal_title.pack(side="left")
        self._ghost(head, "", lambda: self._cal_move(1), icon="chevron_right", width=34, height=32).pack(side="right")
        self._ghost(head, "Today", self._cal_today, width=68, height=32).pack(side="right", padx=6)
        self._ghost(head, "", lambda: self._cal_move(-1), icon="chevron_left", width=34, height=32).pack(side="right")
        self._rule(left).pack(fill="x", padx=1)
        grid = ctk.CTkFrame(left, fg_color="transparent")
        grid.pack(fill="both", expand=True, padx=12, pady=(8, 12))
        for c, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
            grid.grid_columnconfigure(c, weight=1, uniform="d")
            self._section(grid, name, anchor="center").grid(row=0, column=c, pady=(2, 6))
        self.cal_cells = []
        for r in range(6):
            grid.grid_rowconfigure(r + 1, weight=1, uniform="w")
            for c in range(7):
                b = ctk.CTkButton(grid, text="", width=30, height=30, font=self.f_body, fg_color="transparent",
                                  text_color=INK, hover_color=FAINT, corner_radius=RADIUS, anchor="n",
                                  border_width=1, border_color=CARD)
                b.grid(row=r + 1, column=c, sticky="nsew", padx=2, pady=2)
                self.cal_cells.append(b)

    def _cal_move(self, step):
        m = self.cal_month - 1 + step
        self.cal_year, self.cal_month = self.cal_year + m // 12, m % 12 + 1
        self._cal_render()

    def _cal_today(self):
        today = date.today()
        self.cal_year, self.cal_month, self.cal_day = today.year, today.month, today
        self._cal_render()

    def _cal_pick(self, day):
        self.cal_day = day
        self._cal_render()

    def _cal_render(self):
        first = date(self.cal_year, self.cal_month, 1)
        self.cal_title.configure(text=first.strftime("%B %Y"))
        counts = collections.Counter(e["date"] for e in self.data["events"])
        days = list(self._calmod.Calendar(0).itermonthdates(self.cal_year, self.cal_month))
        days += [days[-1] + timedelta(days=i + 1) for i in range(42 - len(days))]
        today = date.today()
        for cell, day in zip(self.cal_cells, days):
            n = counts.get(day.isoformat(), 0)
            mark = "\n" + ("●" * min(n, 3)) if n else "\n"
            inside = day.month == self.cal_month
            picked = day == self.cal_day
            cell.configure(
                text=f"{day.day}{mark}", command=lambda d=day: self._cal_pick(d),
                text_color=ACCENT if day == today else INK if inside else MUTED,
                fg_color=ACCENT_SOFT if picked else "transparent",
                hover_color=ACCENT_SOFT if picked else FAINT,
                border_color=ACCENT if day == today else ACCENT_SOFT if picked else CARD,
                font=self.f_head if day == today else self.f_body)
        self.cal_day_label.configure(text=self.cal_day.strftime("%A, %d %B %Y"))
        for w in self.cal_events.winfo_children():
            w.destroy()
        events = sorted((e for e in self.data["events"] if e["date"] == self.cal_day.isoformat()),
                        key=lambda e: e["time"] or "99")
        if not events:
            self._empty(self.cal_events, "calendar", "Nothing planned",
                        "Add something for this day below.").pack(pady=32)
        for e in events:
            row = ctk.CTkFrame(self.cal_events, fg_color="transparent")
            row.pack(fill="x", pady=(8, 0))
            ctk.CTkLabel(row, text=e["time"] or "All day", font=self.f_mono, text_color=ACCENT, width=64,
                         anchor="w").pack(side="left", anchor="n", pady=2)
            self._quiet(row, "", lambda ev=e: self._cal_delete(ev), icon="close", width=28, height=26).pack(
                side="right", anchor="n")
            ctk.CTkLabel(row, text=e["title"], font=self.f_body, text_color=INK, anchor="w", justify="left",
                         wraplength=190).pack(side="left", fill="x", expand=True)

    def _cal_add(self):
        title, when = self.ev_title.get().strip(), self.ev_time.get().strip().replace(".", ":")
        if not title:
            return
        if when:
            try:
                when = datetime.strptime(when if ":" in when else when + ":00", "%H:%M").strftime("%H:%M")
            except ValueError:
                messagebox.showinfo("Time", "Write the time like 14:30, or leave it empty.")
                return
        self.data["events"].append({"id": f"e{int(time.time() * 1000)}", "date": self.cal_day.isoformat(),
                                    "time": when, "title": title, "reminded": False})
        save_json(DATA_PATH, self.data)
        self.ev_title.delete(0, "end")
        self.ev_time.delete(0, "end")
        self._cal_render()

    def _cal_delete(self, event):
        self.data["events"].remove(event)
        save_json(DATA_PATH, self.data)
        self._cal_render()

    def _cal_remind(self):
        """Tray + bar reminder 10 minutes before a timed event (checked every 20 seconds)."""
        now = datetime.now()
        for e in self.data.get("events", []):
            if e.get("reminded") or not e["time"] or e["date"] != now.date().isoformat():
                continue
            start = datetime.strptime(f"{e['date']} {e['time']}", "%Y-%m-%d %H:%M")
            minutes = (start - now).total_seconds() / 60
            if -30 <= minutes <= 10:
                e["reminded"] = True
                save_json(DATA_PATH, self.data)
                when = "now" if minutes <= 0.5 else f"in {int(round(minutes))} min"
                if not self.dictating and not self.processing:
                    self.pill.set("msg", f"{e['time']}  {e['title'][:28]}  ({when})", 8)
                try:
                    if self.tray:
                        self.tray.notify(f"{e['time']}  {e['title']}", f"Gist Flow: starting {when}")
                except Exception:
                    pass

    def _today_line(self):
        today = date.today().isoformat()
        events = sorted((e for e in self.data.get("events", []) if e["date"] == today), key=lambda e: e["time"] or "99")
        if not events:
            return ""
        return "Today:  " + "   ·   ".join(f"{e['time'] or 'all day'} {e['title']}" for e in events[:3])

    # ================================================================= Dictionary / Snippets
    def _page_dictionary(self, page):
        self._title(page, "Dictionary", "Names and words the app should spell correctly (Northwind, Okafor, KPI...).\n"
                                        "To force a fix, write it as:   heard => correct      "
                                        "for example   north wind => Northwind")
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.pack(fill="x")
        self.dict_entry = self._field(row, height=38, placeholder_text="Add a word or name")
        self.dict_entry.pack(side="left", fill="x", expand=True)
        self.dict_entry.bind("<Return>", lambda _e: self._dict_add())
        self._primary(row, "Add", self._dict_add, width=90, height=38).pack(side="left", padx=(8, 0))
        self._section(page, "Your words").pack(fill="x", pady=(24, 4))
        self._rule(page).pack(fill="x")
        self.dict_box = self._scroller(page)
        self.dict_box.pack(fill="both", expand=True)
        self._render_dict()

    def _dict_add(self):
        word = self.dict_entry.get().strip()
        if word and word not in self.data["dictionary"]:
            self.data["dictionary"].append(word)
            save_json(DATA_PATH, self.data)
            self._render_dict()
        self.dict_entry.delete(0, "end")

    def _render_dict(self):
        self._render_list(self.dict_box, self.data["dictionary"],
                          lambda w: tuple(p.strip() for p in w.split("=>", 1)) if "=>" in w else w,
                          ("book", "No words yet", "Add the names the app keeps getting wrong."),
                          self._render_dict)

    def _page_snippets(self, page):
        self._title(page, "Snippets", "Say a short phrase and the app types the full text for you.\n"
                                      "Example: say \"my email\" and it types your email address.")
        self.snip_trigger = self._field(page, height=38, placeholder_text="When I say...   (e.g. my email)")
        self.snip_trigger.pack(fill="x")
        self.snip_text = self._textbox(page, height=76, fg_color=CARD, border_width=1, border_spacing=6)
        self.snip_text.pack(fill="x", pady=(8, 0))
        foot = ctk.CTkFrame(page, fg_color="transparent")
        foot.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(foot, text="Type the full text in the box above, then add.", font=self.f_small,
                     text_color=MUTED).pack(side="left")
        self._primary(foot, "Add snippet", self._snip_add, width=120).pack(side="right")
        self._section(page, "Your snippets").pack(fill="x", pady=(16, 4))
        self._rule(page).pack(fill="x")
        self.snip_box = self._scroller(page)
        self.snip_box.pack(fill="both", expand=True)
        self._render_snips()

    def _snip_add(self):
        trig, text = self.snip_trigger.get().strip(), self.snip_text.get("1.0", "end").strip()
        if trig and text:
            self.data["snippets"].append({"trigger": trig, "text": text})
            save_json(DATA_PATH, self.data)
            self.snip_trigger.delete(0, "end")
            self.snip_text.delete("1.0", "end")
            self._render_snips()

    def _render_snips(self):
        self._render_list(self.snip_box, self.data["snippets"],
                          lambda s: (f"\"{s['trigger']}\"", s["text"][:90].replace("\n", " ")),
                          ("bolt", "No snippets yet", "Add a phrase above and the text it should type."),
                          self._render_snips)

    def _render_list(self, box, items, label, empty, rerender):
        """Rows with a Remove action. `label(item)` gives a string, or (name, detail)."""
        for w in box.winfo_children():
            w.destroy()
        if not items:
            icon, title, hint = empty if isinstance(empty, tuple) else ("note", empty, "")
            self._empty(box, icon, title, hint).pack(pady=36)
            return

        def remove(item):
            items.remove(item)
            save_json(DATA_PATH, self.data)
            rerender()

        for item in items:
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x")
            text = label(item)
            name, detail = text if isinstance(text, tuple) else (text, "")
            ctk.CTkLabel(row, text=name, font=self.f_head if detail else self.f_body, text_color=INK,
                         anchor="w").pack(side="left", padx=(2, 0), pady=8)
            self._quiet(row, "Remove", lambda i=item: remove(i), width=66, height=26).pack(side="right", padx=2)
            if detail:
                ctk.CTkLabel(row, text="→   " + detail, font=self.f_body, text_color=MUTED,
                             anchor="w").pack(side="left", padx=(12, 0))
            self._rule(box).pack(fill="x")

    # ================================================================= Settings
    def _setting_section(self, parent, title, first=False):
        """A group heading in Settings. Follow it with _setting_row() calls."""
        self._section(parent, title).pack(fill="x", padx=4, pady=(4 if first else 28, 4))
        self._rule(parent).pack(fill="x", padx=4)

    def _setting_row(self, parent, label, hint):
        """One setting: name and hint on the left. Pack the control into the returned frame, side="right"."""
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", padx=4, pady=(10, 9))
        left = ctk.CTkFrame(r, fg_color="transparent")
        left.pack(side="left")
        ctk.CTkLabel(left, text=label, font=self.f_head, text_color=INK, anchor="w", height=22).pack(anchor="w")
        ctk.CTkLabel(left, text=hint, font=self.f_small, text_color=MUTED, anchor="w", height=18).pack(anchor="w")
        self._rule(parent).pack(fill="x", padx=4)
        return r

    def _page_settings(self, page):
        self._title(page, "Settings", "Transcription runs on this PC with no account. AI summaries are optional and use your own key.")
        foot = ctk.CTkFrame(page, fg_color="transparent")
        foot.pack(side="bottom", fill="x", pady=(12, 0))
        self._ghost(foot, "Open recordings folder", lambda: (os.makedirs(RECORDINGS_DIR, exist_ok=True),
                                                             open_in_explorer(RECORDINGS_DIR)),
                    icon="folder", width=200).pack(side="left")
        card = self.settings_box = self._scroller(page)      # feature modules add their sections here
        card.pack(fill="both", expand=True)

        def row(label, hint):
            return self._setting_row(card, label, hint)

        def menu(parent, values, value, cmd, width=170):
            m = self._dropdown(parent, values, width=width, command=cmd)
            m.set(value)
            m.pack(side="right")
            return m

        def switch(parent, key, default, cmd=None):
            var = tk.BooleanVar(value=self.cfg.get(key, default))

            def changed():
                self.cfg[key] = var.get()
                self._save_prefs()
                if cmd:
                    cmd()
            self._switch(parent, variable=var, command=changed).pack(side="right")
            return var

        self._setting_section(card, "Dictation", first=True)
        menu(row("Dictation shortcut", "Hold to talk. Add Space for hands-free."),
             list(HOTKEYS), self.hotkey_name, self._set_hotkey)
        menu(row("Dictation model", "Bigger models are more accurate but slower. Each downloads once."),
             list(MODELS), self._dictation_label(), self._set_dictation_model, width=300)
        menu(row("Writing style", "Formal keeps full punctuation. Very casual is lower-case."),
             STYLES, self.cfg.get("style", "Formal"), lambda v: (self.cfg.update(style=v), self._save_prefs()))
        r = row("Language spoken", "Used for dictation and for files.")
        self._dropdown(r, list(LANGUAGES), variable=self.lang_var,
                       command=lambda _v: self._save_prefs()).pack(side="right")
        switch(row("Type the text automatically", "Off: the text is only copied, you paste it with Ctrl+V."),
               "auto_paste", True)
        switch(row("Remove filler words", "Drops um, uh, erm from dictations."), "remove_fillers", True)
        switch(row("Sounds", "A short tone when listening starts and stops."), "sounds", True)

        switch(row("Keep the dictation model in memory", "Off: memory is freed after 5 idle minutes, and the "
                   "next dictation takes a few seconds longer to start."), "keep_model", False)

        self._setting_section(card, "Meetings and files")
        menu(row("Files and meetings model", "Which model transcribes recordings."),
             [FILE_MODEL_AUTO] + list(MODELS), self.cfg.get("file_model", FILE_MODEL_AUTO),
             self._set_file_model, width=300)
        menu(row("Microphone", "Which microphone to listen to."),
             ["Windows default"] + self._microphones(), self.cfg.get("microphone") or "Windows default",
             lambda v: (self.cfg.update(microphone="" if v == "Windows default" else v), self._save_prefs()),
             width=300)
        switch(row("Meetings: record computer sound too", "Captures the other people on a call, not just you."),
               "meeting_system", True)

        r = row("Voice commands", "Hold the shortcut + Alt and say what to change: tasks, events, notes.")
        self._ghost(r, "Show examples", self._voice_help, width=140).pack(side="right")

        self._setting_section(card, "App")
        switch(row("Start with Windows", "Gist Flow is ready as soon as you sign in."), "autostart", False,
               self._apply_autostart)
        switch(row("Show the small bar when idle", "The bar at the bottom of the screen."), "show_pill", True,
               lambda: (setattr(self.pill, "visible_idle", self.cfg["show_pill"]), self.pill.draw()))
        self.dark_var = switch(row("Dark mode", "Easier on the eyes at night."), "dark",
                               ctk.get_appearance_mode() == "Dark",
                               lambda: (ctk.set_appearance_mode("Dark" if self.cfg["dark"] else "Light"),
                                        self._note_tag_colors(), self.projects_page.refresh()))

        self._setting_section(card, "AI")
        if ai:
            ai.AISettings(self, card).pack(fill="x", padx=4, pady=(12, 8))
        else:
            ctk.CTkLabel(card, text="The AI module could not be loaded, so summaries are unavailable.",
                         font=self.f_small, text_color=MUTED, anchor="w").pack(fill="x", padx=4, pady=12)

    def _microphones(self):
        try:
            import sounddevice as sd
            api = sd.default.hostapi
            names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0 and d["hostapi"] == api]
            return list(dict.fromkeys(names))
        except Exception:
            return []

    def _apply_autostart(self):
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_SET_VALUE)
            if self.cfg.get("autostart"):
                if FROZEN:
                    command = f'"{sys.executable}" --hidden'
                else:
                    exe = os.path.join(APP_DIR, "venv", "Scripts", "pythonw.exe")
                    command = f'"{exe}" "{os.path.join(APP_DIR, "app.py")}" --hidden'
                winreg.SetValueEx(key, "GistFlow", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "GistFlow")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except OSError as e:
            messagebox.showerror("Start with Windows", f"Could not change the setting:\n{e}")

    def _set_hotkey(self, name):
        self.hotkey_name = name
        self.hotkey.required = set(HOTKEYS[name])
        self.hotkey.reset()
        self._update_tip()
        self._save_prefs()

    def _dictation_label(self):
        label = self.cfg.get("dictation_model", DEFAULT_MODEL)
        return label if label in MODELS else DEFAULT_MODEL

    def _set_dictation_model(self, label):
        self.cfg["dictation_model"] = label
        self._save_prefs()
        name = MODELS[label]
        if name not in self.models:
            self.pill.set("busy", f"Loading {name}")
        threading.Thread(target=self._preload, daemon=True).start()

    def _set_file_model(self, label):
        self.cfg["file_model"] = label
        self._save_prefs()

    def _save_prefs(self):
        if not hasattr(self, "speed"):
            return
        self.cfg.update(speed=self.speed.get(), language=self.lang_var.get(), timestamps=self.ts_var.get(),
                        hotkey=self.hotkey_name,
                        appearance="Dark" if self.cfg.get("dark") else "Light")
        save_json(CONFIG_PATH, self.cfg)

    # ================================================================= dictation
    def _dictation_model_name(self):
        return MODELS[self._dictation_label()]

    def _preload(self):
        name = self._dictation_model_name()
        try:
            self._model(name, on_download=lambda n: self.events.put(("model_download", n)))
            self.events.put(("model_ready", name, None))
        except Exception as e:
            self.events.put(("model_ready", name, f"{type(e).__name__}: {e}"))

    def _on_model_download(self, name):
        if not self.dictating:
            self.pill.set("busy", f"Downloading {name} ({MODEL_SIZES.get(name, '')}, one time)")

    def _on_model_ready(self, name, error):
        if error:
            self.pill.set("warn", f"Could not load {name}", 4)
            messagebox.showerror("Speech model", f"Could not download or load '{name}'.\n\n{error}\n\n"
                                                 "Check your internet connection, or pick another model.")
        elif self.pill.mode == "busy" and not self.processing:
            self.pill.set("ok", f"✓  {name} is ready", 2)

    def _sound(self, freq):
        if not self.cfg.get("sounds", True):
            return

        def beep():
            try:
                import winsound
                winsound.Beep(freq, 70)
            except Exception:
                pass
        threading.Thread(target=beep, daemon=True).start()

    def _begin(self, mode):
        """Start listening. The bar comes up first and stays until the text is typed."""
        if self.dictating or self.processing:
            self.hotkey.reset()
            return False
        self.pill.set(mode)
        self.update_idletasks()
        try:
            self.mic.device = self.cfg.get("microphone") or None
            self.mic.start()
        except Exception:
            self.pill.set("warn", "No microphone found", 2.5)
            self.hotkey.reset()
            return False
        self.dictating = True
        self.note_mode = False
        if self._dictation_model_name() not in self.models:   # freed while idle: start loading while they talk
            threading.Thread(target=self._preload, daemon=True).start()
        self._sound(880)
        return True

    def _on_hk(self, what):
        if what == "start":
            self._begin("rec")
        elif what == "note" and self.dictating:
            self.note_mode = True
        elif what == "note_start":
            if self._begin("latch"):
                self.hotkey.latch()
                self.note_mode = True
        elif what == "click_start":
            if self._begin("latch"):
                self.hotkey.latch()
        elif what == "tap" and self.dictating:
            self.after(520, self._tap_timeout)       # wait for a second tap (hands-free)
        elif what == "latch" and self.dictating:
            self.pill.set("latch")
        elif what == "cancel" and self.dictating:
            self.hotkey.reset()
            self.mic.stop_array()
            self.dictating = False
            self.pill.set("msg", "Cancelled", 1.0)
        elif what in ("stop", "stop_click") and self.dictating:
            self.hotkey.reset()
            self._finish_dictation()
        elif what == "paste_last":
            self._paste_last()

    def _tap_timeout(self):
        if self.hotkey.state == "tapwait" and self.dictating:
            self.hotkey.reset()
            self.mic.stop_array()
            self.dictating = False
            self.pill.set("idle")

    def _finish_dictation(self):
        audio = self.mic.stop_array()
        self.dictating = False
        self._sound(660)
        if audio is None or len(audio) < RATE * 0.4:
            self.pill.set("idle")
            return
        self.processing = True
        ready = self._dictation_model_name() in self.models
        self.pill.set("busy", "Transcribing" if ready else "Loading the model")
        threading.Thread(target=self._dictate_worker, daemon=True,
                         args=(audio, LANGUAGES.get(self.lang_var.get()))).start()

    def _dictate_worker(self, audio, language):
        try:
            model = self._model(self._dictation_model_name())
            words = [w for w in self.data["dictionary"] if "=>" not in w]
            words += [w.split("=>", 1)[1].strip() for w in self.data["dictionary"] if "=>" in w]
            segments, _ = model.transcribe(audio, language=language, beam_size=1,
                                           vad_filter=True, condition_on_previous_text=False,
                                           hotwords=" ".join(words) or None)
            raw = " ".join(s.text.strip() for s in segments)
            text = polish(raw, self.cfg, self.data)
            self.events.put(("dictated", text, len(audio) / RATE))
        except Exception as e:
            self.events.put(("dictated", None, f"{type(e).__name__}: {e}"))

    def _on_dictated(self, text, secs):
        self.processing = False
        if text is None:
            self.last_error = secs
            self.pill.set("warn", "Something went wrong", 3)
            return
        if not text:
            self.pill.set("warn", "Didn't catch that", 2)
            return
        if self.note_mode:                      # shortcut + Alt: a command, or else a quick note
            self.note_mode = False
            done = self._voice_command(text)
            if done:
                self.pill.set("ok", "✓  " + (done if len(done) <= 46 else done[:45] + "…"), 3.5)
                return
            self._note_new(text, quick=True, open_it=self.pages["Notes"].winfo_ismapped())
            self.pill.set("ok", "✓  Saved to Notes", 1.8)
            return
        import pyperclip

        self.data["history"].append({"t": datetime.now().isoformat(timespec="seconds"), "text": text,
                                     "secs": round(secs, 1), "words": len(text.split())})
        self.data["history"] = self.data["history"][-1000:]
        save_json(DATA_PATH, self.data)
        try:
            pyperclip.copy(text + ("" if text.endswith("\n") else " "))
        except Exception:
            self.pill.set("warn", "Could not copy the text", 3)
            return
        if self.cfg.get("auto_paste", True):
            threading.Thread(target=self._paste, daemon=True).start()
            self.pill.set("ok", "✓  Done", 1.2)
        else:
            self.pill.set("ok", "✓  Copied. Press Ctrl+V", 2.5)
        if self.pages["Home"].winfo_ismapped():
            self.after(500, self._render_home)

    def _paste_last(self):
        if self.dictating or self.processing or not self.data["history"]:
            return
        import pyperclip

        pyperclip.copy(self.data["history"][-1]["text"] + " ")
        threading.Thread(target=self._paste, daemon=True).start()
        self.pill.set("ok", "✓  Pasted last transcript", 1.5)

    def _paste(self):
        from pynput.keyboard import Controller, Key

        end = time.time() + 1.5
        while self.hotkey.pressed and time.time() < end:    # wait until the shortcut keys are up
            time.sleep(0.03)
        time.sleep(0.08)
        kb = Controller()
        with kb.pressed(Key.ctrl):
            kb.press("v")
            kb.release("v")

    # ================================================================= tray / lifecycle
    def _start_tray(self):
        try:
            import pystray

            menu = pystray.Menu(
                pystray.MenuItem("Open Gist Flow", lambda: self.events.put(("show",)), default=True),
                pystray.MenuItem("Record / stop meeting", lambda: self.events.put(("meeting",))),
                pystray.MenuItem("Paste last transcript", lambda: self.events.put(("hk", "paste_last"))),
                pystray.MenuItem("Quit Gist Flow", lambda: self.events.put(("quit",))),
            )
            self.tray = pystray.Icon("GistFlow", make_icon(64), "Gist Flow", menu)
            self.tray.run_detached()
        except Exception:
            self.tray = None
        threading.Thread(target=self._instance_server, daemon=True).start()

    def _instance_server(self):
        try:
            srv = socket.socket()
            srv.bind(("127.0.0.1", INSTANCE_PORT))
            srv.listen(2)
            while True:
                conn, _ = srv.accept()
                conn.close()
                self.events.put(("show",))
        except OSError:
            pass

    def _show_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def _on_show(self):
        self._show_window()

    def _on_quit(self):
        self._quit()

    def _on_close(self):
        if self.tray is None:
            self._quit()
            return
        self.withdraw()
        if not self.cfg.get("tray_tip_shown"):
            self.cfg["tray_tip_shown"] = True
            save_json(CONFIG_PATH, self.cfg)
            try:
                self.tray.notify(f"Still running. Hold {self.hotkey_name} to dictate. "
                                 "Right-click this icon to quit.", "Gist Flow")
            except Exception:
                pass

    def _quit(self):
        if self.meeting.active:
            self.meeting.stop()         # finish writing the MP3 before closing
        self._save_prefs()
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        os._exit(0)

    # ================================================================= event pump
    def _pump(self):
        try:
            for _ in range(200):
                kind, *args = self.events.get_nowait()
                getattr(self, f"_on_{kind}")(*args)
        except queue.Empty:
            pass
        self.pill.tick(self.mic.level if self.dictating else 0.0)
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self._ticks % 330 == 5:
            self._cal_remind()
        if self._ticks % 170 == 9:                   # about every 10 seconds
            self._free_idle_models()
        if self.dictating and self.mic.elapsed() > MAX_DICTATION:
            self.hotkey.reset()
            self._finish_dictation()
        if self.meeting.active:
            what = "you + computer sound" if self.meeting.system_ok else "microphone"
            self.rec_info.configure(text=f"Recording  {stamp(self.meeting.elapsed())}   ({what})")
        elif self.meeting.error:
            err, self.meeting.error = self.meeting.error, None
            self._rec_button(False)
            self.rec_info.configure(text="")
            messagebox.showerror("Meeting recording", err)
        self.after(60, self._pump)

    def _on_status(self, text, pct=None):
        self._status(text, pct)

    def _on_job(self, job):
        if job not in self.jobs:                     # cleared while the worker was still reporting
            return
        self._update_row(job)
        if job is self.selected:
            self.t_meta.configure(text=self._meta(job))
        self._refresh_files()

    def _on_line(self, job):
        if job is not self.selected or job not in self.jobs or job.state != "Working":
            return
        self._update_row(job)
        new = job.lines[self.shown:]
        if not new:
            return
        ts = self.ts_var.get()
        text = "\n".join(l if ts else l.split("] ", 1)[-1] for l in new)
        at_end = self.text.yview()[1] > 0.98
        self.text.insert("end", ("\n" if self.shown else "") + text)
        self.shown = len(job.lines)
        if at_end:
            self.text.see("end")

    def _on_finished(self, msg):
        self._status(msg, 100 if any(j.state == "Done" for j in self.jobs) else 0)
        self._refresh_files()
        if any(j.state == "Waiting" for j in self.jobs):
            self._start_worker()

    def _on_error(self, title, msg):
        self._refresh_files()
        messagebox.showerror(title, msg)


def already_running():
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=0.4):
            return True     # the running copy shows its window when we connect
    except OSError:
        return False


def selftest(out_path):
    """Import every bundled and optional module, write the results as JSON, return an exit code.

    ``python app.py --selftest result.json`` (or ``"Gist Flow.exe" --selftest result.json``)
    checks that a source checkout or a frozen build has everything it needs, without opening
    a window, loading a speech model, reading saved keys or changing any settings. The exit
    code is 0 when every module imported and 1 otherwise.
    """
    import importlib
    import platform
    modules = [
        "customtkinter", "tkinterdnd2", "PIL", "numpy", "faster_whisper", "ctranslate2",
        "onnxruntime", "av", "sounddevice", "soundfile", "soundcard", "pystray",
        "pystray._win32", "pynput", "pynput.keyboard._win32", "pynput.mouse._win32",
        "pyperclip", "theme", "projects", "voice_commands", "importer", "ai", "anthropic",
        "google.genai", "google.auth", "keyring", "keyring.backends.Windows",
    ]
    report = {"app": __version__, "python": platform.python_version(), "frozen": FROZEN,
              "platform": platform.platform(), "modules": {}}
    for name in modules:
        try:
            module = importlib.import_module(name)
            report["modules"][name] = {"ok": True, "version": getattr(module, "__version__", None)}
        except BaseException as exc:    # a broken bundle can raise anything, including SystemExit
            report["modules"][name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    # The key store and both SDK clients must construct. No saved key is read and nothing is
    # sent: building a client opens no connection, and the key below is a placeholder.
    checks = {"ai: credential store": lambda: ai._keyring() is not None or 1 / 0,
              "ai: anthropic client": lambda: ai._client("sk-ant-selftest-placeholder"),
              "ai: gemini client": lambda: ai._gemini_client("selftest-placeholder")}
    for name, check in checks.items():
        try:
            check()
            report["modules"][name] = {"ok": True}
        except BaseException as exc:
            report["modules"][name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    report["ok"] = all(m["ok"] for m in report["modules"].values())
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    return 0 if report["ok"] else 1


def main():
    if "--selftest" in sys.argv:        # python app.py --selftest result.json
        where = sys.argv.index("--selftest") + 1
        sys.exit(selftest(sys.argv[where] if where < len(sys.argv) else "selftest.json"))
    if already_running():
        return
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GistFlow")
        except Exception:
            pass
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    app = App()
    if "--hidden" in sys.argv and app.tray is not None:
        app.withdraw()
    files = [a for a in sys.argv[1:] if os.path.isfile(a)]
    if files:
        app.show_page("Files")
        app._add(files)
    app.mainloop()


if __name__ == "__main__":
    main()
