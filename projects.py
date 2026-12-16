"""Projects: a small, local, Notion-style task tracker for Gist Flow.

The module has two halves:

* Plain functions that work on the app's data dict (``ensure``, ``add_task``,
  ``find_task``, ``set_status`` ...). They have no UI and are what the voice
  commands call.
* ``ProjectsPage``, the page itself: a project switcher, a board with three
  status columns (drag a card, or use its move links), a sortable table,
  quick-add, search and filters, and ``TaskEditor`` for the details.

Data lives in ``data["projects"]``::

    [{"id": "p...", "name": "My tasks", "created": "2026-12-16T10:00:00",
      "tasks": [{"id": "t...", "title": "Send the report", "status": "To do",
                 "priority": "Medium", "due": "2026-12-18", "assignee": "",
                 "notes": "", "created": "...", "done_at": ""}]}]

``data["project_current"]`` holds the id of the project that is open, which is
also where a task goes when no project is named.
"""

from __future__ import annotations

import difflib
import itertools
import os
import re
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from tkinter import messagebox

import customtkinter as ctk

try:                                   # Pillow draws the smooth rounded cards and tick boxes
    from PIL import Image, ImageDraw, ImageTk
except ImportError:                    # without it they are plain rectangles
    Image = ImageDraw = ImageTk = None

from theme import ACCENT, ACCENT_SOFT, BORDER, CARD, GREEN, INK, MUTED, PAGE, RED

STATUSES = ("To do", "In progress", "Done")
PRIORITIES = ("Low", "Medium", "High")
DEFAULT_PROJECT = "My tasks"
FILTERS = ("All", "Due this week", "Overdue", "High priority")

_ids = itertools.count()
_PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2}
_STATUS_RANK = {s: i for i, s in enumerate(STATUSES)}
_STOPWORDS = {"the", "a", "an", "my", "our", "task", "to", "of", "for", "and"}


# ============================================================ data functions
def _now():
    return datetime.now().isoformat(timespec="seconds")


def _new_id(prefix):
    """A unique id: prefix, the time in milliseconds, then a three digit counter."""
    return f"{prefix}{int(time.time() * 1000)}{next(_ids) % 1000:03d}"


def _norm(text):
    """Lower case, without punctuation, for comparing names and titles."""
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).lower()).split())


def _tokens(text):
    """The words of a title that matter for matching; plurals are folded together."""
    words = [w for w in _norm(text).split() if w not in _STOPWORDS]
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words}


def normal_status(value):
    """Map any spelling ("in-progress", "DONE") to one of STATUSES. Unknown gives "To do"."""
    key = _norm(value).replace(" ", "")
    return {"todo": "To do", "inprogress": "In progress", "doing": "In progress", "done": "Done",
            "complete": "Done", "completed": "Done"}.get(key, "To do")


def normal_priority(value):
    """Map any spelling to one of PRIORITIES. Unknown gives "Medium"."""
    key = _norm(value)
    if key in ("high", "urgent", "top", "highest", "critical", "important"):
        return "High"
    if key in ("low", "lowest", "minor"):
        return "Low"
    return "Medium"


def ensure(data):
    """Make sure ``data["projects"]`` exists, has a project, and every task has every field.

    Safe to call as often as you like. Returns the list of projects.
    """
    projects = data.get("projects")
    if not isinstance(projects, list):
        projects = data["projects"] = []
    if not projects:
        projects.append({"id": _new_id("p"), "name": DEFAULT_PROJECT, "created": _now(), "tasks": []})
    for project in projects:
        project.setdefault("id", _new_id("p"))
        project.setdefault("name", "Untitled")
        project.setdefault("created", _now())
        tasks = project.setdefault("tasks", [])
        for task in tasks:
            task.setdefault("id", _new_id("t"))
            task.setdefault("title", "Untitled")
            task["status"] = task.get("status") if task.get("status") in STATUSES else normal_status(
                task.get("status", ""))
            task["priority"] = task.get("priority") if task.get("priority") in PRIORITIES else "Medium"
            for key in ("due", "assignee", "notes", "done_at"):
                task.setdefault(key, "")
            task.setdefault("created", _now())
    if not any(p["id"] == data.get("project_current") for p in projects):
        data["project_current"] = projects[0]["id"]
    return projects


def current_project(data):
    """The project that is open in the page. Tasks with no project named go here."""
    projects = ensure(data)
    return next(p for p in projects if p["id"] == data["project_current"])


def set_current_project(data, project):
    data["project_current"] = project["id"]


def get_project(data, project_id):
    return next((p for p in ensure(data) if p["id"] == project_id), None)


def find_project(data, name, cutoff=0.72):
    """Find a project by name: exact first, then "contains", then the closest spelling.

    Returns the project dict or None.
    """
    wanted = _norm(name)
    wanted = re.sub(r"^(the|my|our) | (project|list|board)$", "", wanted).strip()
    if not wanted:
        return None
    projects = ensure(data)
    for project in projects:
        if _norm(project["name"]) == wanted:
            return project
    best, best_score = None, 0.0
    for project in projects:
        have = _norm(project["name"])
        if not have:
            continue
        score = difflib.SequenceMatcher(None, wanted, have).ratio()
        if _tokens(wanted) and _tokens(wanted) <= _tokens(have):
            score = max(score, 0.9)
        if score > best_score:
            best, best_score = project, score
    return best if best_score >= cutoff else None


def _unique_name(data, name, skip=None):
    """Project names are unique so they can be picked from a menu: "Name", "Name (2)" ..."""
    taken = {_norm(p["name"]) for p in ensure(data) if p is not skip}
    name = " ".join(str(name).split()) or "Untitled"
    candidate, n = name, 2
    while _norm(candidate) in taken:
        candidate, n = f"{name} ({n})", n + 1
    return candidate


def add_project(data, name):
    """Create a project and return it. If one with that exact name exists, return that instead."""
    name = " ".join(str(name).split())
    for project in ensure(data):
        if _norm(project["name"]) == _norm(name):
            return project
    project = {"id": _new_id("p"), "name": _unique_name(data, name), "created": _now(), "tasks": []}
    data["projects"].append(project)
    return project


def rename_project(data, project, name):
    """Rename a project. Returns the name it ended up with."""
    project["name"] = _unique_name(data, name, skip=project)
    return project["name"]


def delete_project(data, project):
    """Delete a project and its tasks. There is always at least one project left."""
    projects = ensure(data)
    if project in projects:
        projects.remove(project)
    ensure(data)


def _resolve_project(data, project, create=True):
    """Accept a project dict, a name or None and return the project dict."""
    if isinstance(project, dict):
        return project
    if not project:
        return current_project(data)
    found = find_project(data, project)
    if found:
        return found
    return add_project(data, project) if create else current_project(data)


def add_task(data, title, project=None, due="", priority="Medium", assignee="", status="To do", notes=""):
    """Add a task and return it.

    ``project`` may be a project dict, a project name (created when it does not
    exist) or None for the project that is open. ``due`` is "YYYY-MM-DD" or "".
    """
    target = _resolve_project(data, project)
    task = {"id": _new_id("t"), "title": " ".join(str(title).split()) or "Untitled", "status": "To do",
            "priority": priority if priority in PRIORITIES else normal_priority(priority), "due": due or "",
            "assignee": " ".join(str(assignee or "").split()), "notes": notes or "", "created": _now(),
            "done_at": ""}
    set_status(task, status)
    target["tasks"].append(task)
    return task


def all_tasks(data):
    """Every (project, task) pair."""
    return [(project, task) for project in ensure(data) for task in project["tasks"]]


def project_of(data, task):
    """The project a task belongs to, or None."""
    return next((p for p in ensure(data) if any(t is task for t in p["tasks"])), None)


def match_score(query, title):
    """How well spoken text matches a task title, from 0 to 1."""
    q, t = _norm(query), _norm(title)
    if not q or not t:
        return 0.0
    if q == t:
        return 1.0
    qt, tt = _tokens(q), _tokens(t)
    score = difflib.SequenceMatcher(None, q, t).ratio() * 0.9
    if qt and tt:
        if qt <= tt:
            score = max(score, 0.86 + 0.1 * len(qt) / len(tt))
        elif tt <= qt:
            score = max(score, 0.72 + 0.1 * len(tt) / len(qt))
        else:
            # count words that are the same or nearly the same ("invoice" / "invoices", small typos)
            hits = sum(1 for w in qt if w in tt or difflib.get_close_matches(w, tt, 1, 0.84))
            share = hits / len(qt)
            if share >= 0.6:
                score = max(score, 0.45 + 0.4 * share)
    if q in t:
        score = max(score, 0.85)
    return min(score, 1.0)


def find_task(data, text, project=None, prefer_open=True, cutoff=0.6):
    """Find the task whose title best matches ``text`` (fuzzy).

    Returns ``(project, task)`` or None. ``project`` limits the search to one
    project (dict or name). When two tasks match equally, an unfinished one
    wins if ``prefer_open``, then the newest.
    """
    pairs = all_tasks(data)
    if project:
        only = project if isinstance(project, dict) else find_project(data, project)
        pairs = [(p, t) for p, t in pairs if p is only]
    best, best_key = None, None
    for index, (proj, task) in enumerate(pairs):
        score = match_score(text, task["title"])
        if score < cutoff:
            continue
        key = (round(score, 2), prefer_open and task["status"] != "Done", task.get("created", ""), index)
        if best_key is None or key > best_key:
            best, best_key = (proj, task), key
    return best


def set_status(task, status):
    """Set a task's status. Returns True if it changed."""
    status = status if status in STATUSES else normal_status(status)
    if task.get("status") == status:
        return False
    task["status"] = status
    task["done_at"] = _now() if status == "Done" else ""
    return True


def set_due(task, due):
    """Set the due date: a ``date``, "YYYY-MM-DD", or "" to clear it."""
    task["due"] = due.isoformat() if isinstance(due, date) else (due or "")


def set_priority(task, priority):
    task["priority"] = priority if priority in PRIORITIES else normal_priority(priority)


def assign(task, assignee):
    task["assignee"] = " ".join(str(assignee or "").split())


def delete_task(data, task):
    """Remove a task from whichever project holds it. Returns True if it was found."""
    project = project_of(data, task)
    if not project:
        return False
    project["tasks"] = [t for t in project["tasks"] if t is not task]
    return True


def move_task(data, task, project):
    """Move a task to another project (dict or name; a new name creates the project)."""
    target = _resolve_project(data, project)
    source = project_of(data, task)
    if source is target:
        return target
    if source:
        source["tasks"] = [t for t in source["tasks"] if t is not task]
    target["tasks"].append(task)
    return target


def progress(project):
    """``(done, total)`` for a project."""
    tasks = project.get("tasks", [])
    return sum(t["status"] == "Done" for t in tasks), len(tasks)


def due_state(task, today=None):
    """"overdue", "today", "week" (later this week) or "" - always "" for finished tasks."""
    if not task.get("due") or task.get("status") == "Done":
        return ""
    today = today or date.today()
    try:
        due = date.fromisoformat(task["due"])
    except ValueError:
        return ""
    if due < today:
        return "overdue"
    if due == today:
        return "today"
    return "week" if due <= today + timedelta(days=6 - today.weekday()) else ""


def format_due(iso, today=None):
    """"2026-12-18" -> "Fri 18 Dec" (or Today / Tomorrow / Yesterday; the year when it differs)."""
    if not iso:
        return ""
    today = today or date.today()
    try:
        due = date.fromisoformat(iso[:10])
    except ValueError:
        return iso
    delta = (due - today).days
    if delta in (-1, 0, 1):
        return ("Yesterday", "Today", "Tomorrow")[delta + 1]
    text = f"{due:%a} {due.day} {due:%b}"
    return text if due.year == today.year else f"{text} {due.year}"


def assignees(project):
    """Names used in a project, sorted."""
    return sorted({t["assignee"] for t in project.get("tasks", []) if t.get("assignee")}, key=str.lower)


def filter_tasks(tasks, text="", only="All", assignee="", today=None):
    """Tasks that match the search text, one of FILTERS and an assignee ("" for anyone)."""
    words = _norm(text).split()
    out = []
    for task in tasks:
        if words:
            hay = _norm(" ".join((task["title"], task["assignee"], task["notes"], task["priority"], task["status"])))
            if not all(w in hay for w in words):
                continue
        state = due_state(task, today)
        if only == "Due this week" and state not in ("today", "week"):
            continue
        if only == "Overdue" and state != "overdue":
            continue
        if only == "High priority" and (task["priority"] != "High" or task["status"] == "Done"):
            continue
        if assignee == "Unassigned" and task["assignee"]:
            continue
        if assignee and assignee != "Unassigned" and task["assignee"].lower() != assignee.lower():
            continue
        out.append(task)
    return out


def sort_tasks(tasks, key="due", reverse=False):
    """Sort by "due", "priority", "status", "title" or "assignee". Empty values go last."""
    def due_key(t):
        return (not t["due"], t["due"])

    keys = {
        "due": lambda t: (due_key(t), _PRIORITY_RANK[t["priority"]], t["title"].lower()),
        "priority": lambda t: (_PRIORITY_RANK[t["priority"]], due_key(t), t["title"].lower()),
        "status": lambda t: (_STATUS_RANK[t["status"]], due_key(t), _PRIORITY_RANK[t["priority"]]),
        "title": lambda t: t["title"].lower(),
        "assignee": lambda t: (not t["assignee"], t["assignee"].lower(), due_key(t)),
    }
    return sorted(tasks, key=keys.get(key, keys["due"]), reverse=reverse)


def parse_due(text, today=None):
    """Turn what somebody typed into "YYYY-MM-DD". "" stays "", nonsense gives None.

    Understands ISO dates and everything ``voice_commands.parse_date`` does
    ("tomorrow", "friday", "18 dec", "in 3 days").
    """
    text = (text or "").strip()
    if not text:
        return ""
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    try:
        from voice_commands import parse_date
    except ImportError:
        return None
    found = parse_date(text, today)
    return found.isoformat() if found else None


# ====================================================================== page
def _pick(pair):
    """The light or dark colour of a theme pair, for plain tk widgets and canvas items."""
    if isinstance(pair, (tuple, list)):
        return pair[1] if ctk.get_appearance_mode() == "Dark" else pair[0]
    return pair


class _Sheet:
    """A canvas that scrolls up and down, with a slim scrollbar that shows only when needed.

    Tasks are drawn straight onto it rather than built from widgets: a few
    hundred cards or rows appear in a few milliseconds, where the same number
    of widgets would take seconds.
    """

    def __init__(self, parent, scale, on_width):
        self.on_width, self.width, self.height = on_width, 0, 0
        self.canvas = tk.Canvas(parent, highlightthickness=0, bd=0, bg=_pick(CARD), takefocus=0,
                                yscrollincrement=max(1, int(40 * scale)))
        self.bar = ctk.CTkScrollbar(parent, command=self.canvas.yview, width=12, fg_color=CARD,
                                    button_color=BORDER, button_hover_color=MUTED)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.bind("<Configure>", self._resized)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self._shown = False

    def _resized(self, event):
        changed = event.width != self.width
        self.width = event.width
        if changed:
            self.on_width()
        self._update_bar()

    def _wheel(self, event):
        if self.height > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def set_height(self, height):
        """Tell the sheet how tall its content is."""
        self.height = height
        self.canvas.configure(scrollregion=(0, 0, max(1, self.width), max(1, height)))
        self._update_bar()

    def _update_bar(self):
        need = self.height > self.canvas.winfo_height() > 1
        if need and not self._shown:
            self.bar.place(in_=self.canvas, relx=1.0, rely=0, relheight=1.0, anchor="ne")
        elif not need and self._shown:
            self.bar.place_forget()
            self.canvas.yview_moveto(0)
        self._shown = need


class ProjectsPage:
    """The Projects page. Build it once, then call ``refresh()`` when it is shown or data changed."""

    BOARD_LIMIT = 100     # cards drawn per column before "Show more"
    TABLE_LIMIT = 400     # rows drawn before "Show more"
    COLUMNS = (("title", "Task", 0), ("status", "Status", 112), ("priority", "Priority", 88),
               ("due", "Due", 176), ("assignee", "Assignee", 112))

    def __init__(self, app, parent):
        self.app, self.parent = app, parent
        ensure(app.data)
        self.view = app.cfg.get("projects_view", "Board")
        if self.view not in ("Board", "Table"):
            self.view = "Board"
        self.only = "All"
        self.who = ""
        self.sort_key, self.sort_reverse = "status", False
        self.limit = {}                  # how many cards/rows are drawn, per column or "table"
        self._fonts, self._images = {}, {}
        self._search_job = None
        self._drag = None
        self._built_view = None
        self._tasks = []                 # what the current view is showing
        self._rows, self._row_height = [], 1
        self._hits = {}                  # per column: where each card and link was drawn
        self._hover = None
        self.editor = None

        app._title(parent, "Projects", "Plan your work: tasks on a board or in a table. "
                                       "Add them here or by voice in command mode.")
        self._build()
        self.refresh()

    # ----------------------------------------------------------- small helpers
    def _px(self, n):
        """Scale a size for canvas drawing (customtkinter scales its own widgets)."""
        return int(round(n * self.k))

    def _font(self, base, weight=None, overstrike=False):
        """A tk font matching one of the app's CTkFonts at the current scaling."""
        family, size = base.cget("family"), base.cget("size")
        weight = weight or base.cget("weight")
        key = (family, size, weight, overstrike, self.k)
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(family=family, size=-self._px(size), weight=weight,
                                           overstrike=overstrike)
        return self._fonts[key]

    def _fit(self, text, font, width):
        """Shorten text with an ellipsis so it fits ``width`` pixels."""
        if font.measure(text) <= width:
            return text
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if font.measure(text[:mid] + "…") <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low].rstrip() + "…"

    def _shape(self, width, height, radius, fill, outline, tick=None):
        """A smooth rounded rectangle as an image (a tk canvas cannot draw one). None without Pillow."""
        if Image is None or width < 2 or height < 2:
            return None
        key = (width, height, radius, _pick(fill), _pick(outline), tick and _pick(tick))
        if key not in self._images:
            if len(self._images) > 300:
                self._images.clear()
            s = 3
            image = Image.new("RGB", (width * s, height * s), _pick(CARD))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((0, 0, width * s - 1, height * s - 1), radius * s, fill=_pick(outline))
            line = max(1, round(self.k)) * s
            draw.rounded_rectangle((line, line, width * s - 1 - line, height * s - 1 - line),
                                   max(0, radius * s - line), fill=_pick(fill))
            if tick:
                w, h = width * s, height * s
                draw.line((w * 0.24, h * 0.52, w * 0.43, h * 0.70, w * 0.77, h * 0.30), fill=_pick(tick),
                          width=max(2, int(w * 0.11)), joint="curve")
            self._images[key] = ImageTk.PhotoImage(image.resize((width, height), Image.LANCZOS))
        return self._images[key]

    def _segmented(self, parent, values, command, **kw):
        return ctk.CTkSegmentedButton(parent, values=values, font=self.app.f_small, height=32, fg_color=BORDER,
                                      unselected_color=CARD, unselected_hover_color=BORDER,
                                      selected_color=ACCENT_SOFT, selected_hover_color=ACCENT_SOFT,
                                      text_color=INK, command=command, **kw)

    def _menu(self, parent, values, command, width=150, font=None):
        return ctk.CTkOptionMenu(parent, values=values, width=width, height=32, font=font or self.app.f_small,
                                 dropdown_font=self.app.f_body, fg_color=CARD, button_color=BORDER,
                                 text_color=INK, button_hover_color=MUTED, dynamic_resizing=False,
                                 command=command)

    @property
    def project(self):
        return current_project(self.app.data)

    def _saved(self):
        """Persist and redraw after any change."""
        self.app.save_data()
        self.refresh()

    # ------------------------------------------------------------------ layout
    def _build(self):
        app, page = self.app, self.parent
        self.k = ctk.ScalingTracker.get_widget_scaling(page)

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.pack(fill="x")
        self.project_menu = self._menu(head, [DEFAULT_PROJECT], self._project_pick, width=250, font=app.f_head)
        self.project_menu.configure(height=36)
        self.project_menu.pack(side="left")
        app._ghost(head, "＋  New project", self._project_new, width=128).pack(side="left", padx=(10, 0))
        app._ghost(head, "Rename", self._project_rename, width=78).pack(side="left", padx=(6, 0))
        app._ghost(head, "Delete", self._project_delete, width=72).pack(side="left", padx=(6, 0))
        self.view_switch = self._segmented(head, ["Board", "Table"], self._set_view)
        self.view_switch.set(self.view)
        self.view_switch.pack(side="right")

        prog = ctk.CTkFrame(page, fg_color="transparent")
        prog.pack(fill="x", pady=(12, 0))
        self.progress_text = ctk.CTkLabel(prog, text="", font=app.f_small, text_color=MUTED, anchor="w")
        self.progress_text.pack(side="left")
        self.flag_today = ctk.CTkLabel(prog, text="", font=app.f_small, text_color=ACCENT)
        self.flag_today.pack(side="right", padx=(12, 0))
        self.flag_overdue = ctk.CTkLabel(prog, text="", font=app.f_small, text_color=RED)
        self.flag_overdue.pack(side="right", padx=(12, 0))
        self.progress_bar = ctk.CTkProgressBar(prog, height=6, progress_color=GREEN, fg_color=BORDER)
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=(12, 0))

        add = ctk.CTkFrame(page, fg_color="transparent")
        add.pack(fill="x", pady=(12, 0))
        self.quick = ctk.CTkEntry(add, height=38, font=app.f_body,
                                  placeholder_text="Add a task and press Enter.  Try: Send the report due Friday, "
                                                   "high priority")
        self.quick.pack(side="left", fill="x", expand=True)
        self.quick.bind("<Return>", lambda _e: self._quick_add())
        app._primary(add, "Add task", self._quick_add, width=96, height=38).pack(side="left", padx=(8, 0))

        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 10))
        self.search = ctk.CTkEntry(bar, width=190, height=32, font=app.f_small, placeholder_text="Search tasks")
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", self._search_typed)
        self.filter_switch = self._segmented(bar, list(FILTERS), self._set_filter)
        self.filter_switch.set("All")
        self.filter_switch.pack(side="left", padx=(10, 0))
        self.who_menu = self._menu(bar, ["Anyone"], self._set_who, width=140)
        self.who_menu.pack(side="right")
        self.count_text = ctk.CTkLabel(bar, text="", font=app.f_small, text_color=MUTED)
        self.count_text.pack(side="right", padx=10)

        self.content = ctk.CTkFrame(page, fg_color="transparent")
        self.content.pack(fill="both", expand=True)

    def _build_board(self):
        """The three columns. Built once; the cards are redrawn on every change."""
        self.cols, self.col_heads, self.sheets = {}, {}, {}
        self.content.grid_rowconfigure(0, weight=1)
        for i, status in enumerate(STATUSES):
            self.content.grid_columnconfigure(i, weight=1, uniform="board")
            col = self.app._card(self.content)
            col.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 2 else 6))
            head = ctk.CTkLabel(col, text=status, font=self.app.f_head, anchor="w")
            head.pack(fill="x", padx=16, pady=(12, 6))
            holder = tk.Frame(col, bg=_pick(CARD))
            holder.pack(fill="both", expand=True, padx=self._px(10), pady=(0, self._px(12)))
            sheet = _Sheet(holder, self.k, lambda s=status: self._draw_column(s))
            sheet.canvas.pack(fill="both", expand=True)
            canvas = sheet.canvas
            canvas.bind("<ButtonPress-1>", lambda e, s=status: self._board_press(e, s))
            canvas.bind("<B1-Motion>", self._drag_move)
            canvas.bind("<ButtonRelease-1>", lambda e, s=status: self._board_release(e, s))
            canvas.bind("<Motion>", lambda e, s=status: self._board_hover(e, s))
            canvas.bind("<Leave>", lambda e, s=status: self._board_hover(None, s))
            self.cols[status], self.col_heads[status], self.sheets[status] = col, head, sheet

    def _build_table(self):
        """A header strip and a scrolling sheet of rows. Built once; rows are redrawn on every change."""
        card = self.app._card(self.content)
        card.pack(fill="both", expand=True)
        holder = tk.Frame(card, bg=_pick(CARD))
        holder.pack(fill="both", expand=True, padx=self._px(12), pady=self._px(10))
        self.table_head = tk.Canvas(holder, height=self._px(34), highlightthickness=0, bd=0, bg=_pick(CARD),
                                    cursor="hand2")
        self.table_head.pack(fill="x")
        self.table_head.bind("<ButtonRelease-1>", self._head_click)
        tk.Frame(holder, bg=_pick(BORDER), height=max(1, self._px(1))).pack(fill="x")
        self.table = _Sheet(holder, self.k, self._draw_table)
        self.table.canvas.pack(fill="both", expand=True)
        self.table.canvas.bind("<ButtonRelease-1>", self._table_click)
        self.table.canvas.bind("<Motion>", self._table_hover)
        self.table.canvas.bind("<Leave>", lambda _e: self._table_hover(None))

    # ----------------------------------------------------------------- refresh
    def refresh(self):
        """Redraw everything from ``app.data``. Call when the page is shown or data changed elsewhere."""
        try:
            if not self.parent.winfo_exists():
                return
        except tk.TclError:
            return
        ensure(self.app.data)
        self.k = ctk.ScalingTracker.get_widget_scaling(self.parent)
        project = self.project

        names = [p["name"] for p in self.app.data["projects"]]
        self.project_menu.configure(values=names)
        self.project_menu.set(project["name"])

        done, total = progress(project)
        self.progress_bar.set(done / total if total else 0)
        self.progress_text.configure(
            text=f"{done} of {total} done  ·  {round(100 * done / total)}%" if total else "No tasks yet")
        states = [due_state(t) for t in project["tasks"]]
        overdue, today = states.count("overdue"), states.count("today")
        for label, text in ((self.flag_today, f"{today} due today" if today else ""),
                            (self.flag_overdue, f"{overdue} overdue" if overdue else "")):
            label.configure(text=text)
            label.pack_forget()
            if text:
                label.pack(side="right", padx=(12, 0))
        self.progress_bar.pack_forget()
        if total:
            self.progress_bar.pack(side="left", fill="x", expand=True, padx=(12, 0))

        people = assignees(project)
        if self.who and self.who != "Unassigned" and self.who not in people:
            self.who = ""
        self.who_menu.configure(values=["Anyone"] + people + (["Unassigned"] if people else []))
        self.who_menu.set(self.who or "Anyone")
        self._render()

    def _filtering(self):
        return bool(self.search.get().strip() or self.only != "All" or self.who)

    def _render(self):
        """Draw the tasks of the open project in the current view."""
        self._search_job = None
        project = self.project
        tasks = self._tasks = filter_tasks(project["tasks"], self.search.get(), self.only, self.who)
        total = len(project["tasks"])
        self.count_text.configure(text=f"{len(tasks)} of {total} shown" if self._filtering() and total else "")

        mode = self.view if total and (tasks or not self._filtering()) else "empty"
        key = (mode, ctk.get_appearance_mode(), self.k, total == 0, project["id"] if mode == "empty" else "")
        if key != self._built_view:
            for child in self.content.winfo_children():
                child.destroy()
            for i in range(3):
                self.content.grid_columnconfigure(i, weight=0, uniform="")
            self._built_view = key
            self._images.clear()
            self._hover = None
            if mode == "Board":
                self._build_board()
            elif mode == "Table":
                self._build_table()
            else:
                self._build_empty(total)
        if mode == "Board":
            for status in STATUSES:
                self._draw_column(status)
        elif mode == "Table":
            self._draw_table()

    def _build_empty(self, total):
        box = self.app._card(self.content)
        box.pack(fill="both", expand=True)
        inner = ctk.CTkFrame(box, fg_color="transparent")
        inner.place(relx=0.5, rely=0.42, anchor="center")
        if total:
            ctk.CTkLabel(inner, text="Nothing matches", font=self.app.f_head).pack()
            ctk.CTkLabel(inner, text="No task in this project fits the search and filters.", font=self.app.f_body,
                         text_color=MUTED).pack(pady=(4, 14))
            self.app._ghost(inner, "Clear search and filters", self._clear_filters, width=190).pack()
        else:
            ctk.CTkLabel(inner, text=f"{self.project['name']} has no tasks yet", font=self.app.f_head).pack()
            ctk.CTkLabel(inner, font=self.app.f_body, text_color=MUTED, justify="center",
                         text="Type one in the box above and press Enter.\n"
                              "You can add a date, a priority and a person in the same line:\n"
                              "“Call the supplier due tomorrow, high priority, assign to Ada”").pack(pady=(4, 0))

    # ------------------------------------------------------------------- board
    def _column_tasks(self, status):
        mine = [t for t in self._tasks if t["status"] == status]
        if status == "Done":
            return sorted(mine, key=lambda t: t.get("done_at", ""), reverse=True)
        return sort_tasks(mine, "due")

    def _draw_column(self, status):
        """Draw one status column: its cards, or a hint when it is empty."""
        if not self._built_view or self._built_view[0] != "Board" or status not in self.sheets:
            return
        sheet, px = self.sheets[status], self._px
        canvas = sheet.canvas
        try:
            canvas.delete("all")
        except tk.TclError:
            return
        mine = self._column_tasks(status)
        self.col_heads[status].configure(text=f"{status}   {len(mine)}")
        hits = self._hits[status] = []
        width = sheet.width
        if width <= 1:
            return                                    # not laid out yet; drawn again when it is
        limit = self.limit.get(status, self.BOARD_LIMIT)
        left = px(2)

        def cards(card_width):
            canvas.delete("all")
            hits.clear()
            bottom = px(2)
            for task in mine[:limit]:
                bottom = self._draw_card(canvas, task, left, bottom, card_width, hits) + px(8)
            return bottom

        room = canvas.winfo_height()
        card_width = width - 2 * left
        sure_to_scroll = min(len(mine), limit) * px(80) > room > 1     # no card is shorter than that
        y = 0 if sure_to_scroll else cards(card_width)
        if sure_to_scroll or y > room > 1:            # it scrolls: leave room for the scrollbar
            card_width = width - left - px(16)
            y = cards(card_width)
        small = self._font(self.app.f_small)
        if len(mine) > limit:
            item = canvas.create_text(left + card_width // 2, y + px(6), anchor="n", font=small, fill=_pick(ACCENT),
                                      text=f"Show {min(self.BOARD_LIMIT, len(mine) - limit)} more "
                                           f"({len(mine) - limit} hidden)")
            box = canvas.bbox(item)
            hits.append({"task": None, "y0": box[1] - px(6), "y1": box[3] + px(6), "links": [],
                         "more": limit + self.BOARD_LIMIT})
            y = box[3] + px(14)
        if not mine:
            hint = {"To do": "Nothing waiting.", "In progress": "Drag a task here when you start it.",
                    "Done": "Finished tasks land here."}[status]
            if self._filtering():
                hint = "No matches in this column."
            canvas.create_text(px(8), px(8), anchor="nw", text=hint, font=small, fill=_pick(MUTED),
                               width=max(px(60), width - px(24)))
        sheet.set_height(y)

    def _draw_card(self, canvas, task, x, y, width, hits):
        """Draw one task card at (x, y) and return the y of its bottom edge.

        A card shows the title, then priority / due date / assignee, then the links that move it.
        """
        px, done = self._px, task["status"] == "Done"
        small, pad = self._font(self.app.f_small), px(12)
        inner, right = x + pad, x + width - pad
        title = canvas.create_text(inner, y + px(11), anchor="nw", width=width - 2 * pad, text=task["title"],
                                   font=self._font(self.app.f_body, overstrike=done),
                                   fill=_pick(MUTED if done else INK))
        line_y = canvas.bbox(title)[3] + px(5)

        def text(at, words, color, anchor="nw", font=small):
            item = canvas.create_text(at, line_y, anchor=anchor, text=words, font=font, fill=_pick(color))
            return item, canvas.bbox(item)

        dot = {"High": RED, "Medium": ACCENT, "Low": BORDER}[task["priority"]]
        _item, box = text(inner, "●", MUTED if done else dot)
        _item, box = text(box[2] + px(5), task["priority"],
                          RED if task["priority"] == "High" and not done else MUTED)
        room = right - box[2] - px(12)                 # what is left of the line for the due date
        if task["assignee"]:
            _item, who = text(right, self._fit(task["assignee"], small, width // 3), MUTED, "ne")
            room = who[0] - box[2] - px(22)
        if done and task.get("done_at"):
            text(box[2] + px(12), self._fit("Done " + format_due(task["done_at"]).lower(), small, room), GREEN)
        elif task["due"]:
            state = due_state(task)
            words, color = format_due(task["due"]), MUTED
            font = self._font(self.app.f_small, weight="bold" if state in ("overdue", "today") else "normal")
            if state == "overdue":                    # red and bold already say it when space is short
                color = RED
                words = "Overdue · " + words if font.measure("Overdue · " + words) <= room else words
            elif state == "today":
                words, color = "Due today", ACCENT
            text(box[2] + px(12), self._fit(words, font, room), color, font=font)

        line_y = box[3] + px(7)
        links = []
        index = STATUSES.index(task["status"])
        if index > 0:
            item, box = text(inner, "← " + ("Reopen" if done else STATUSES[index - 1]), MUTED)
            links.append((box, STATUSES[index - 1], item))
        if index < 2:
            item, box = text(right, ("Start" if index == 0 else "Done") + " →", MUTED, "ne")
            links.append((box, STATUSES[index + 1], item))
        bottom = box[3] + px(11)

        image = self._shape(width, bottom - y, px(10), PAGE, BORDER)
        if image:
            canvas.tag_lower(canvas.create_image(x, y, anchor="nw", image=image))
        else:
            canvas.tag_lower(canvas.create_rectangle(x, y, x + width - 1, bottom - 1, fill=_pick(PAGE),
                                                     outline=_pick(BORDER)))
        hits.append({"task": task, "y0": y, "y1": bottom, "links": links})
        return bottom

    def _board_hit(self, event, status):
        """What is under the mouse in a column: ``(card, link)``; either may be None."""
        sheet = getattr(self, "sheets", {}).get(status)
        if sheet is None:
            return None, None
        x, y = sheet.canvas.canvasx(event.x), sheet.canvas.canvasy(event.y)
        grow = self._px(5)
        for card in self._hits.get(status, []):
            if card["y0"] <= y < card["y1"]:
                for link in card["links"]:
                    box = link[0]
                    if box[0] - grow <= x <= box[2] + grow and box[1] - grow <= y <= box[3] + grow:
                        return card, link
                return card, None
        return None, None

    def _board_hover(self, event, status):
        """Light up the link under the mouse and show a hand over anything clickable."""
        card, link = self._board_hit(event, status) if event is not None else (None, None)
        sheet = getattr(self, "sheets", {}).get(status)
        if sheet is None:
            return
        now = (status, link[2]) if link else None
        try:
            if self._hover and self._hover != now and self._hover[0] in self.sheets:
                self.sheets[self._hover[0]].canvas.itemconfigure(self._hover[1], fill=_pick(MUTED))
            if link:
                sheet.canvas.itemconfigure(link[2], fill=_pick(ACCENT))
            sheet.canvas.configure(cursor="hand2" if card else "")
        except tk.TclError:
            pass
        self._hover = now

    def _show_more(self, key, limit):
        self.limit[key] = limit
        self._render()

    def _move(self, task, status):
        if set_status(task, status):
            self._saved()

    # ---- press a card to open it; press, drag over another column and let go to move it
    def _board_press(self, event, status):
        card, link = self._board_hit(event, status)
        self._drag = None
        if card:
            self._drag = {"card": card, "link": link, "task": card["task"], "x": event.x_root, "y": event.y_root,
                          "ghost": None, "over": None}

    def _drag_move(self, event):
        drag = self._drag
        if not drag or not drag["task"] or drag["link"]:
            return
        if drag["ghost"] is None:
            if abs(event.x_root - drag["x"]) + abs(event.y_root - drag["y"]) < self._px(8):
                return
            ghost = tk.Toplevel(self.parent)
            ghost.overrideredirect(True)
            ghost.attributes("-topmost", True)
            try:
                ghost.attributes("-alpha", 0.9)
            except tk.TclError:
                pass
            ghost.configure(bg=_pick(ACCENT))
            title = drag["task"]["title"]
            tk.Label(ghost, text=title if len(title) < 44 else title[:42] + "…", font=self._font(self.app.f_body),
                     fg=_pick(INK), bg=_pick(ACCENT_SOFT), bd=0).pack(padx=2, pady=2, ipadx=self._px(12),
                                                                     ipady=self._px(8))
            drag["ghost"] = ghost
        drag["ghost"].geometry(f"+{event.x_root + self._px(12)}+{event.y_root + self._px(10)}")
        over = self._column_at(event.x_root, event.y_root)
        if over != drag["over"]:
            drag["over"] = over
            for status, col in self.cols.items():
                target = status == over and status != drag["task"]["status"]
                col.configure(border_color=ACCENT if target else BORDER, border_width=2 if target else 1)

    def _board_release(self, event, status):
        drag, self._drag = self._drag, None
        if not drag:
            return
        if drag["ghost"] is not None:                 # the end of a drag
            drag["ghost"].destroy()
            for col in self.cols.values():
                col.configure(border_color=BORDER, border_width=1)
            over = self._column_at(event.x_root, event.y_root)
            if over and set_status(drag["task"], over):
                self._saved()
            return
        card, link = self._board_hit(event, status)   # a plain click
        if card is not drag["card"]:
            return
        if "more" in card:
            self._show_more(status, card["more"])
        elif link:
            self._move(card["task"], link[1])
        else:
            self.open_task(card["task"])

    def _column_at(self, x, y):
        """Which status column is under a screen position, if any."""
        for status, col in getattr(self, "cols", {}).items():
            try:
                if (col.winfo_rootx() <= x < col.winfo_rootx() + col.winfo_width()
                        and col.winfo_rooty() <= y < col.winfo_rooty() + col.winfo_height()):
                    return status
            except tk.TclError:
                return None
        return None

    # ------------------------------------------------------------------- table
    def _table_columns(self, width):
        """Where each column starts and how wide it is, for the header and the rows alike."""
        px = self._px
        fixed = sum(px(w) for _k, _t, w in self.COLUMNS)
        x, out = px(40), {}
        for key, _text, w in self.COLUMNS:
            w = px(w) if w else max(px(120), width - px(40) - fixed - px(18))
            out[key] = (x, w)
            x += w
        return out

    def _draw_table(self):
        """Draw the header and every row of the table."""
        if not self._built_view or self._built_view[0] != "Table":
            return
        canvas, head, px = self.table.canvas, self.table_head, self._px
        try:
            canvas.delete("all")
            head.delete("all")
        except tk.TclError:
            return
        width = self.table.width
        if width <= 1:
            return
        columns = self._table_columns(width)
        bold, small = self._font(self.app.f_small, weight="bold"), self._font(self.app.f_small)
        for key, text, _w in self.COLUMNS:
            arrow = ("  ▼" if self.sort_reverse else "  ▲") if key == self.sort_key else ""
            head.create_text(columns[key][0], px(17), anchor="w", text=text + arrow, font=bold,
                             fill=_pick(INK if key == self.sort_key else MUTED))

        rows = sort_tasks(self._tasks, self.sort_key, self.sort_reverse)
        limit = self.limit.get("table", self.TABLE_LIMIT)
        self._rows, self._row_height = rows[:limit], px(38)
        height = self._row_height
        self._hover_row = canvas.create_rectangle(0, -height, width, 0, fill=_pick(PAGE), width=0)
        box_size = px(18)
        for i, task in enumerate(self._rows):
            middle = i * height + height // 2
            done = task["status"] == "Done"
            image = self._shape(box_size, box_size, px(5), GREEN if done else CARD, GREEN if done else MUTED,
                                tick=CARD if done else None)
            if image:
                canvas.create_image(px(10), middle, anchor="w", image=image)
            else:
                canvas.create_rectangle(px(10), middle - box_size // 2, px(10) + box_size, middle + box_size // 2,
                                        outline=_pick(MUTED), fill=_pick(GREEN if done else CARD))
            state = due_state(task)
            due, due_color, due_weight = format_due(task["due"]), MUTED, "normal"
            if state == "overdue":
                due, due_color, due_weight = "Overdue · " + due, RED, "bold"
            elif state == "today":
                due, due_color, due_weight = "Due today", ACCENT, "bold"
            status_color = GREEN if done else (ACCENT if task["status"] == "In progress" else MUTED)
            cells = (("title", task["title"], MUTED if done else INK, self._font(self.app.f_body, overstrike=done)),
                     ("status", task["status"], status_color, small),
                     ("priority", task["priority"], RED if task["priority"] == "High" and not done else MUTED, small),
                     ("due", due, due_color, self._font(self.app.f_small, weight=due_weight)),
                     ("assignee", task["assignee"], MUTED, small))
            for key, text, color, font in cells:
                if text:
                    x, w = columns[key]
                    canvas.create_text(x, middle, anchor="w", text=self._fit(text, font, w - px(12)), font=font,
                                       fill=_pick(color))
            canvas.create_line(px(4), (i + 1) * height - 1, width - px(18), (i + 1) * height - 1, fill=_pick(BORDER))
        bottom = len(self._rows) * height
        if len(rows) > limit:
            canvas.create_text(width // 2, bottom + height // 2, font=small, fill=_pick(ACCENT),
                               text=f"Show {min(self.TABLE_LIMIT, len(rows) - limit)} more "
                                    f"({len(rows) - limit} hidden)")
            bottom += height
        self.table.set_height(bottom)

    def _table_row(self, event):
        """Index of the row under the mouse (one past the last task is the "show more" row)."""
        return int(self.table.canvas.canvasy(event.y) // max(1, self._row_height))

    def _table_hover(self, event):
        """Tint the row under the mouse."""
        try:
            canvas = self.table.canvas
            row = self._table_row(event) if event is not None else -1
            inside = 0 <= row < len(self._rows) + (len(self._tasks) > len(self._rows))
            top = row * self._row_height if inside else -self._row_height
            canvas.coords(self._hover_row, 0, top, self.table.width, top + self._row_height - 1)
            canvas.configure(cursor="hand2" if inside else "")
        except (tk.TclError, AttributeError):
            pass

    def _table_click(self, event):
        row = self._table_row(event)
        if 0 <= row < len(self._rows):
            task = self._rows[row]
            if event.x < self._px(36):                # the tick box
                self._move(task, "To do" if task["status"] == "Done" else "Done")
            else:
                self.open_task(task)
        elif row == len(self._rows) and len(self._tasks) > len(self._rows):
            self._show_more("table", len(self._rows) + self.TABLE_LIMIT)

    def _head_click(self, event):
        """Sort by the column whose heading was clicked; click again to reverse."""
        for key, (x, w) in self._table_columns(self.table.width).items():
            if x <= event.x < x + w:
                if key == self.sort_key:
                    self.sort_reverse = not self.sort_reverse
                else:
                    self.sort_key, self.sort_reverse = key, False
                self._draw_table()
                return

    # ------------------------------------------------------- toolbar callbacks
    def _set_view(self, view):
        self.view = view
        self.app.cfg["projects_view"] = view
        self.app._save_prefs()
        self._render()

    def _set_filter(self, only):
        self.only = only
        self.limit.clear()
        self._render()

    def _set_who(self, who):
        self.who = "" if who == "Anyone" else who
        self.limit.clear()
        self._render()

    def _search_typed(self, _event=None):
        """Wait until typing pauses before redrawing, so every key press stays instant."""
        if self._search_job:
            self.parent.after_cancel(self._search_job)
        self._search_job = self.parent.after(220, self._render)

    def _clear_filters(self):
        self.search.delete(0, "end")
        if self.parent.focus_get() is not getattr(self.search, "_entry", None):
            try:
                self.search._activate_placeholder()      # customtkinter only does this itself on focus-out
            except AttributeError:
                pass
        self.only, self.who = "All", ""
        self.filter_switch.set("All")
        self.who_menu.set("Anyone")
        self._render()

    def _quick_add(self):
        """Add a task from the box. "due friday", "high priority" and "assign to Ada" are understood."""
        text = self.quick.get().strip()
        if not text:
            return
        fields = {"title": text}
        try:
            from voice_commands import parse_task_text
            fields = parse_task_text(text, loose=False)
        except ImportError:
            pass
        add_task(self.app.data, fields["title"], self.project, due=fields.get("due", ""),
                 priority=fields.get("priority") or "Medium", assignee=fields.get("assignee", ""))
        self.quick.delete(0, "end")
        self._saved()

    # ---------------------------------------------------------------- projects
    def _project_pick(self, name):
        project = next((p for p in self.app.data["projects"] if p["name"] == name), None)
        if project:
            set_current_project(self.app.data, project)
            self.limit.clear()
            self.who = ""
            self.app.save_data()
            self.refresh()

    def _ask(self, title, text, initial=""):
        dialog = ctk.CTkInputDialog(title=title, text=text, font=self.app.f_body, fg_color=PAGE,
                                    button_fg_color=ACCENT, entry_fg_color=CARD, entry_border_color=BORDER,
                                    entry_text_color=INK, text_color=INK)
        if initial:
            dialog.after(150, lambda: (dialog._entry.insert(0, initial), dialog._entry.select_range(0, "end"))
                         if getattr(dialog, "_entry", None) else None)
        return (dialog.get_input() or "").strip()

    def _project_new(self):
        name = self._ask("New project", "What is the project called?")
        if name:
            set_current_project(self.app.data, add_project(self.app.data, name))
            self.limit.clear()
            self._saved()

    def _project_rename(self):
        name = self._ask("Rename project", "New name for this project:", self.project["name"])
        if name:
            rename_project(self.app.data, self.project, name)
            self._saved()

    def _project_delete(self):
        project = self.project
        count = len(project["tasks"])
        detail = f" and its {count} task{'s' if count != 1 else ''}" if count else ""
        if messagebox.askyesno("Delete project", f"Delete “{project['name']}”{detail}?\nThis cannot be undone.",
                               icon="warning", parent=self.parent.winfo_toplevel()):
            delete_project(self.app.data, project)
            self.limit.clear()
            self._saved()

    # ------------------------------------------------------------------ editor
    def open_task(self, task):
        """Open the detail editor for a task."""
        if self.editor is not None and self.editor.winfo_exists():
            self.editor.destroy()
        self.editor = TaskEditor(self, task)


class TaskEditor(ctk.CTkToplevel):
    """The task detail window: title, status, priority, due date, assignee, project, notes; delete."""

    def __init__(self, page, task):
        app = page.app
        super().__init__(app, fg_color=PAGE)
        self.page, self.app, self.task = page, app, task
        self.title("Task")
        self.resizable(False, False)
        width, height = 520, 660
        k = ctk.ScalingTracker.get_window_scaling(self)
        x = app.winfo_rootx() + max(0, (app.winfo_width() - int(width * k)) // 2)
        y = app.winfo_rooty() + max(0, (app.winfo_height() - int(height * k)) // 2 - 20)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.transient(app)
        icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gistflow.ico")
        if os.path.exists(icon):
            self.after(260, lambda: self._safe(lambda: self.iconbitmap(icon)))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=22, pady=18)

        def caption(text):
            ctk.CTkLabel(body, text=text, font=app.f_small, text_color=MUTED, anchor="w").pack(fill="x", pady=(10, 3))

        self.title_entry = ctk.CTkEntry(body, height=42, font=app.f_head, placeholder_text="Task title")
        self.title_entry.insert(0, task["title"])
        self.title_entry.pack(fill="x")

        caption("Status")
        self.status = page._segmented(body, list(STATUSES), None)
        self.status.set(task["status"])
        self.status.pack(fill="x")

        caption("Priority")
        self.priority = page._segmented(body, list(PRIORITIES), None)
        self.priority.set(task["priority"])
        self.priority.pack(fill="x")

        caption("Due date")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        self.due = ctk.CTkEntry(row, width=170, height=34, font=app.f_body, placeholder_text="friday, 18 dec ...")
        self.due.insert(0, task["due"])
        self.due.pack(side="left")
        self.due.bind("<KeyRelease>", lambda _e: self._due_hint())
        today = date.today()
        for text, value in (("Today", today), ("Tomorrow", today + timedelta(days=1)),
                            ("Next week", today + timedelta(days=7 - today.weekday())), ("Clear", None)):
            app._ghost(row, text, lambda v=value: self._set_due(v), width=62 if text != "Next week" else 84,
                       height=34).pack(side="left", padx=(6, 0))
        self.due_hint = ctk.CTkLabel(body, text="", font=app.f_small, text_color=MUTED, anchor="w", height=18)
        self.due_hint.pack(fill="x", pady=(2, 0))

        pair = ctk.CTkFrame(body, fg_color="transparent")
        pair.pack(fill="x", pady=(4, 0))
        pair.grid_columnconfigure((0, 1), weight=1, uniform="pair")
        ctk.CTkLabel(pair, text="Assignee", font=app.f_small, text_color=MUTED, anchor="w").grid(
            row=0, column=0, sticky="ew", pady=(0, 3))
        ctk.CTkLabel(pair, text="Project", font=app.f_small, text_color=MUTED, anchor="w").grid(
            row=0, column=1, sticky="ew", padx=(10, 0), pady=(0, 3))
        people = sorted({t["assignee"] for _p, t in all_tasks(app.data) if t["assignee"]}, key=str.lower)
        self.assignee = ctk.CTkComboBox(pair, values=people or [""], height=34, font=app.f_body,
                                        dropdown_font=app.f_body, fg_color=CARD, border_color=BORDER,
                                        button_color=BORDER, button_hover_color=MUTED, text_color=INK)
        self.assignee.set(task["assignee"])
        self.assignee.grid(row=1, column=0, sticky="ew")
        self.project_menu = page._menu(pair, [p["name"] for p in app.data["projects"]], None, font=app.f_body)
        self.project_menu.configure(height=34)
        self.project_menu.set((project_of(app.data, task) or page.project)["name"])
        self.project_menu.grid(row=1, column=1, sticky="ew", padx=(10, 0))

        caption("Notes")
        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", pady=(14, 0))
        ctk.CTkButton(buttons, text="Delete task", width=104, height=36, font=app.f_body, fg_color="transparent",
                      border_width=1, border_color=RED, text_color=RED, hover_color=ACCENT_SOFT,
                      command=self._delete).pack(side="left")
        app._primary(buttons, "Save", self._save, width=96).pack(side="right")
        app._ghost(buttons, "Cancel", self.destroy, width=84, height=36).pack(side="right", padx=8)
        self.notes = ctk.CTkTextbox(body, font=app.f_body, fg_color=CARD, border_width=1, border_color=BORDER,
                                    corner_radius=8, wrap="word")
        self.notes.insert("1.0", task["notes"])
        self.notes.pack(fill="both", expand=True)

        self._due_hint()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Control-Return>", lambda _e: self._save())
        self.title_entry.bind("<Return>", lambda _e: self._save())
        self.after(120, self._focus)

    def _safe(self, call):
        try:
            if self.winfo_exists():
                call()
        except tk.TclError:
            pass

    def _focus(self):
        self._safe(lambda: (self.lift(), self.grab_set(), self.title_entry.focus_set(),
                            self.title_entry.icursor("end")))

    def _set_due(self, value):
        self.due.delete(0, "end")
        if value:
            self.due.insert(0, value.isoformat())
        self._due_hint()

    def _due_hint(self):
        """Show how the typed date was understood. Returns the ISO date, "" or None when unreadable."""
        text = self.due.get().strip()
        iso = parse_due(text)
        if iso is None:
            self.due_hint.configure(text="Not a date I understand. Try 2026-12-18, friday or 18 dec.",
                                    text_color=RED)
        elif iso:
            when = date.fromisoformat(iso)
            self.due_hint.configure(text=f"{when:%A} {when.day} {when:%B %Y}", text_color=MUTED)
        else:
            self.due_hint.configure(text="No due date", text_color=MUTED)
        return iso

    def _save(self):
        iso = self._due_hint()
        if iso is None:
            self.due.focus_set()
            return
        task, data = self.task, self.app.data
        task["title"] = " ".join(self.title_entry.get().split()) or task["title"]
        set_status(task, self.status.get())
        set_priority(task, self.priority.get())
        set_due(task, iso)
        assign(task, self.assignee.get())
        task["notes"] = self.notes.get("1.0", "end").strip()
        target = next((p for p in data["projects"] if p["name"] == self.project_menu.get()), None)
        if target and target is not project_of(data, task):
            move_task(data, task, target)
        self.destroy()
        self.page._saved()

    def _delete(self):
        if messagebox.askyesno("Delete task", f"Delete “{self.task['title']}”?", icon="warning", parent=self):
            delete_task(self.app.data, self.task)
            self.destroy()
            self.page._saved()
