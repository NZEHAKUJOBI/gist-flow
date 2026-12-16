"""Behaviour checks for the Projects page, the task editor and the import dialog.

Opens the real widgets in a small stand-in for the main window and drives them with synthetic
mouse events. It needs a display, so it is a script rather than a pytest module; pytest runs it
in its own process from test_desktop.py. By hand:

    venv\\Scripts\\python.exe tests\\projects_ui_checks.py <folder for scratch files>
"""
import json, os, sys, time
from datetime import date, timedelta

HERE = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()     # scratch files go here
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import customtkinter as ctk
from theme import INK, ACCENT, ACCENT_HOVER, MUTED, CARD, PAGE, SIDEBAR, BORDER
import projects, importer

MODE, BIG = "Light", False


class StubApp(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode(MODE)
        super().__init__(fg_color=PAGE)
        self.title("Gist Flow (stub)")
        self.geometry("1180x760+60+40")
        self.data, self.cfg = {}, {"last_dir": HERE}
        self.f_title = ctk.CTkFont("Segoe UI", 26, "bold")
        self.f_head = ctk.CTkFont("Segoe UI", 14, "bold")
        self.f_body = ctk.CTkFont("Segoe UI", 13)
        self.f_small = ctk.CTkFont("Segoe UI", 12)
        side = ctk.CTkFrame(self, width=210, corner_radius=0, fg_color=SIDEBAR)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        for n in ("Home", "Files", "Notes", "Calendar", "Projects"):
            ctk.CTkLabel(side, text=n, font=self.f_body, anchor="w").pack(fill="x", padx=20, pady=6)
        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(side="left", fill="both", expand=True, padx=26, pady=22)

    def save_data(self):
        json.dump(self.data, open(os.path.join(HERE, "stub_data.json"), "w"), indent=1)

    def _save_prefs(self):
        json.dump(self.cfg, open(os.path.join(HERE, "stub_config.json"), "w"), indent=1)

    def _card(self, parent, **kw):
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER, **kw)

    def _ghost(self, parent, text, cmd, **kw):
        kw.setdefault("height", 34)
        return ctk.CTkButton(parent, text=text, font=self.f_body, fg_color="transparent", border_width=1,
                             border_color=BORDER, text_color=INK, hover_color=BORDER, command=cmd, **kw)

    def _primary(self, parent, text, cmd, **kw):
        kw.setdefault("height", 36)
        return ctk.CTkButton(parent, text=text, font=self.f_head, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                             command=cmd, **kw)

    def _title(self, parent, text, sub):
        ctk.CTkLabel(parent, text=text, font=self.f_title, anchor="w").pack(fill="x")
        ctk.CTkLabel(parent, text=sub, font=self.f_body, text_color=MUTED, anchor="w",
                     justify="left").pack(fill="x", pady=(2, 16))


def demo(data):
    today = date.today()
    d = lambda n: (today + timedelta(days=n)).isoformat()
    projects.ensure(data)
    mw = projects.add_project(data, "Northwind Audit Tool")
    rows = [
        ("Match the report layout to the sample client PDF", "In progress", "High", d(0), "Jordan"),
        ("Import the manual audit workbook scoring rules", "In progress", "High", d(2), "Jordan"),
        ("Send the draft assessment to the client for review", "To do", "High", d(-2), "Ada"),
        ("Book the site visit to the Riverside plant", "To do", "Medium", d(1), "Sam"),
        ("Write recommendations for the lighting section", "To do", "Medium", d(3), "Ada"),
        ("Check tariff bands against the latest published rates", "To do", "Medium", d(9), ""),
        ("Tidy the shared drive", "To do", "Low", "", ""),
        ("Collect twelve months of electricity bills", "Done", "Medium", d(-6), "Sam"),
        ("Agree the scope with the client", "Done", "High", d(-12), "Jordan"),
        ("Set up the project repository", "Done", "Low", "", "Jordan"),
        ("Prepare the invoice for phase one, including the travel costs for both site visits", "To do", "Medium", d(5), "Ada"),
        ("Review generator run-hours log", "In progress", "Low", d(6), "Sam"),
    ]
    for title, status, pri, due, who in rows:
        projects.add_task(data, title, mw, due=due, priority=pri, assignee=who, status=status,
                          notes="Client wants this before the board meeting.\nUse the numbers from the October bills." if "draft" in title else "")
    web = projects.add_project(data, "Portfolio site")
    projects.add_task(data, "Fix the deploy warning", web, priority="Low")
    if BIG:
        import random
        random.seed(3)
        for i in range(400):
            projects.add_task(data, f"Generated task number {i} with a medium length title", mw,
                              due=d(random.randint(-10, 30)) if i % 3 else "", priority=random.choice(projects.PRIORITIES),
                              assignee=random.choice(["Ada", "Sam", "Jordan", ""]), status=random.choice(projects.STATUSES))
    projects.set_current_project(data, mw)


app = StubApp()
demo(app.data)
t0 = time.perf_counter()
page = projects.ProjectsPage(app, app.container)
app.update()
print(f"build + first render: {time.perf_counter() - t0:.2f}s, tasks: {len(projects.current_project(app.data)['tasks'])}")



fails, count = [], 0


def check(label, got, want):
    global count
    count += 1
    if got != want:
        fails.append(f"{label}: got {got!r}, want {want!r}")


def pump(seconds=0.05):
    end = time.time() + seconds
    while time.time() < end:
        app.update()


def task(title_part):
    return next(t for t in page.project["tasks"] if title_part in t["title"])


def card_of(status, title_part):
    return next(c for c in page._hits[status] if c["task"] and title_part in c["task"]["title"])


def click(canvas, x, y, press=True):
    x, y = int(x), int(y - canvas.canvasy(0))
    rx, ry = canvas.winfo_rootx() + x, canvas.winfo_rooty() + y
    if press:
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, rootx=rx, rooty=ry)
    canvas.event_generate("<ButtonRelease-1>", x=x, y=y, rootx=rx, rooty=ry)
    pump()


pump(0.4)
app.deiconify()
pump(0.3)

# ---------------------------------------------------------------- board
check("starts on board", page._built_view[0], "Board")
check("columns drawn", {s: len([c for c in page._hits[s] if c["task"]]) for s in projects.STATUSES},
      {"To do": 6, "In progress": 3, "Done": 3})
check("head counts", page.col_heads["To do"].cget("text"), "To do   6")
check("progress text", page.progress_text.cget("text"), "3 of 12 done  ·  25%")
check("overdue flag", page.flag_overdue.cget("text"), "1 overdue")
check("first card is the overdue one", page._hits["To do"][0]["task"]["title"].startswith("Send the draft"), True)

# click the "Start ->" link of a card
card = card_of("To do", "Book the site visit")
box = card["links"][-1][0]
click(page.sheets["To do"].canvas, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
check("link moved the task", task("Book the site visit")["status"], "In progress")
check("board redrawn", len([c for c in page._hits["In progress"] if c["task"]]), 4)

# click the back link in the In progress column
card = card_of("In progress", "Book the site visit")
box = card["links"][0][0]
click(page.sheets["In progress"].canvas, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
check("back link moved it back", task("Book the site visit")["status"], "To do")

# drag a card from To do to Done
card = card_of("To do", "Tidy the shared drive")
src_canvas, dst = page.sheets["To do"].canvas, page.cols["Done"]
x, y = 40, int((card["y0"] + card["y1"]) / 2 - src_canvas.canvasy(0))
visible = 0 <= y < src_canvas.winfo_height()
if not visible:                                   # scroll it into view first
    src_canvas.yview_moveto(card["y0"] / max(1, page.sheets["To do"].height))
    pump()
    y = int((card["y0"] + card["y1"]) / 2 - src_canvas.canvasy(0))
rx, ry = src_canvas.winfo_rootx() + x, src_canvas.winfo_rooty() + y
src_canvas.event_generate("<ButtonPress-1>", x=x, y=y, rootx=rx, rooty=ry)
tx, ty = dst.winfo_rootx() + dst.winfo_width() // 2, dst.winfo_rooty() + dst.winfo_height() // 2
for step in range(1, 6):
    mx, my = rx + (tx - rx) * step // 5, ry + (ty - ry) * step // 5
    src_canvas.event_generate("<B1-Motion>", x=mx - src_canvas.winfo_rootx(), y=my - src_canvas.winfo_rooty(),
                              rootx=mx, rooty=my)
    pump(0.02)
check("ghost shown while dragging", page._drag is not None and page._drag["ghost"] is not None, True)
check("target column highlighted", page._drag["over"], "Done")
src_canvas.event_generate("<ButtonRelease-1>", x=tx - src_canvas.winfo_rootx(), y=ty - src_canvas.winfo_rooty(),
                          rootx=tx, rooty=ty)
pump()
check("drag moved the task to Done", task("Tidy the shared drive")["status"], "Done")
check("done_at stamped", bool(task("Tidy the shared drive")["done_at"]), True)
check("drag state cleared", page._drag, None)

# a tiny movement is still a click: opens the editor
card = card_of("To do", "Send the draft")
c = page.sheets["To do"].canvas
c.yview_moveto(0)
pump()
click(c, 60, card["y0"] + 14)
pump(0.4)
check("click opens editor", page.editor is not None and page.editor.winfo_exists(), True)
ed = page.editor
check("editor shows the task", (ed.title_entry.get(), ed.status.get(), ed.priority.get(), ed.assignee.get()),
      ("Send the draft assessment to the client for review", "To do", "High", "Ada"))
ed.title_entry.delete(0, "end")
ed.title_entry.insert(0, "Send the draft to the client")
ed.priority.set("Low")
ed.due.delete(0, "end")
ed.due.insert(0, "not a date")
ed._save()
pump()
check("bad date blocks saving", ed.winfo_exists() and task("Send the draft")["priority"], "High")
ed.due.delete(0, "end")
ed.due.insert(0, "2026-12-24")
ed.assignee.set("Sam")
ed.notes.insert("end", "\nExtra line")
ed.project_menu.set("Portfolio site")
ed._save()
pump(0.2)
moved = projects.find_task(app.data, "Send the draft to the client")
check("editor saved and moved project", (moved[0]["name"], moved[1]["priority"], moved[1]["due"], moved[1]["assignee"],
                                         moved[1]["notes"].endswith("Extra line")),
      ("Portfolio site", "Low", "2026-12-24", "Sam", True))
check("editor closed", ed.winfo_exists(), 0)
check("saved to disk", os.path.exists(os.path.join(HERE, "stub_data.json")), True)

# --------------------------------------------------- quick add, search, filters
page.quick.insert(0, "Call the regulator due tomorrow, high priority, assign to Ada")
page._quick_add()
pump()
new = task("Call the regulator")
check("quick add parsed", (new["title"], new["priority"], new["assignee"], bool(new["due"])),
      ("Call the regulator", "High", "Ada", True))
check("quick add box cleared", page.quick.get(), "")
page.quick.insert(0, "Plan Friday drinks for Sarah")
page._quick_add()
pump()
check("typed text is not over-read", task("Plan Friday")["title"], "Plan Friday drinks for Sarah")

page.search.insert(0, "regulator")
page._search_typed()
pump(0.4)
check("search narrows", [t["title"] for t in page._tasks], ["Call the regulator"])
check("count label", page.count_text.cget("text"), f"1 of {len(page.project['tasks'])} shown")
page.search.delete(0, "end")
page.search.insert(0, "zzzz")
page._render()
pump()
check("no match shows empty state", page._built_view[0], "empty")
page._clear_filters()
pump()
check("clear filters restores board", (page._built_view[0], len(page._tasks)), ("Board", len(page.project["tasks"])))
page._set_filter("High priority")
check("high filter", all(t["priority"] == "High" and t["status"] != "Done" for t in page._tasks) and bool(page._tasks),
      True)
page._set_filter("All")
page._set_who("Sam")
check("assignee filter", {t["assignee"] for t in page._tasks}, {"Sam"})
page._set_who("Anyone")

# ---------------------------------------------------------------- table
page.view_switch.set("Table")
page._set_view("Table")
pump(0.3)
check("table built", (page._built_view[0], len(page._rows)), ("Table", len(page.project["tasks"])))
check("view remembered", app.cfg.get("projects_view"), "Table")
first = page._rows[0]
click(page.table.canvas, 20, page._row_height // 2, press=False)
check("tick box marks done", first["status"], "Done")
row = page._rows.index(first)
click(page.table.canvas, 20, row * page._row_height + 5, press=False)
check("tick again reopens", first["status"], "To do")
cols = page._table_columns(page.table.width)
page.table_head.event_generate("<ButtonRelease-1>", x=cols["priority"][0] + 5, y=10)
pump()
check("sort by priority", (page.sort_key, page._rows[0]["priority"]), ("priority", "High"))
page.table_head.event_generate("<ButtonRelease-1>", x=cols["priority"][0] + 5, y=10)
pump()
check("sort reversed", (page.sort_reverse, page._rows[0]["priority"]), (True, "Low"))
page.table_head.event_generate("<ButtonRelease-1>", x=cols["due"][0] + 5, y=10)
pump()
dues = [t["due"] for t in page._rows if t["due"]]
check("sort by due", dues, sorted(dues))
click(page.table.canvas, cols["title"][0] + 30, page._row_height // 2, press=False)
pump(0.3)
check("row click opens editor", page.editor is not None and page.editor.winfo_exists(), True)
page.editor.destroy()

# ------------------------------------------------------- projects and refresh
before = len(app.data["projects"])
new_project = projects.add_project(app.data, "Voice made")
projects.add_task(app.data, "Added from outside", new_project)
projects.set_current_project(app.data, new_project)
page.refresh()
pump()
check("refresh follows outside changes", (page.project_menu.get(), len(page._rows), before + 1),
      ("Voice made", 1, len(app.data["projects"])))
page._project_pick("Northwind Audit Tool")
pump()
check("project switch", page.project["name"], "Northwind Audit Tool")
empty = projects.add_project(app.data, "Nothing here")
page._project_pick("Northwind Audit Tool")
projects.set_current_project(app.data, empty)
page.refresh()
pump()
check("empty project shows empty state", page._built_view[0], "empty")
page._project_pick("Northwind Audit Tool")
page._set_view("Board")
pump()

# ------------------------------------------------------------- performance
import random
random.seed(5)
big = projects.add_project(app.data, "Big")
for i in range(600):
    projects.add_task(app.data, f"Task number {i} with a reasonably long title to wrap", big,
                      due=f"2026-12-{random.randint(1, 28):02d}" if i % 3 else "",
                      priority=random.choice(projects.PRIORITIES), assignee=random.choice(["Ada", "Sam", ""]),
                      status=random.choice(projects.STATUSES))
projects.set_current_project(app.data, big)
t = time.perf_counter(); page.refresh(); app.update(); board_time = time.perf_counter() - t
t = time.perf_counter(); page._set_view("Table"); app.update(); table_time = time.perf_counter() - t
page.search.insert(0, "number 1")
t = time.perf_counter(); page._render(); app.update(); search_time = time.perf_counter() - t
page.search.delete(0, "end")
print(f"600 tasks: board {board_time:.2f}s, table {table_time:.2f}s, filtered redraw {search_time:.2f}s")
check("board with 600 tasks under 1.5 s", board_time < 1.5, True)
check("table with 600 tasks under 1.5 s", table_time < 1.5, True)
page._render()
pump()
check("table caps rows", len(page._rows), page.TABLE_LIMIT)
rows = len(page._rows)
click(page.table.canvas, 300, rows * page._row_height + 10, press=False)
check("show more extends the table", len(page._rows), 600)

# ------------------------------------------------------------ import dialog
got = []
fake = [{"path": os.path.join(HERE, f"WhatsApp Audio {i}.ogg"), "name": f"WhatsApp Audio {i}.ogg", "size": 1000 * (i + 1),
         "modified": time.time() - i * 86400 * 3, "duration": 10.0 * i or None, "source": "WhatsApp" if i % 2 else "Downloads"}
        for i in range(200)]
importer.find_recordings = lambda extra_dirs=None, limit=500, **kw: [dict(r) for r in fake]
app.data["imported"] = [fake[1]["path"]]
dialog = importer.ImportDialog(app, got.append)
pump(1.0)
check("dialog lists records", (len(dialog.records), len(dialog._rows)), (200, dialog.PAGE_SIZE))
check("already imported known", importer._same_path(fake[1]["path"]) in dialog.imported, True)
check("import disabled at first", dialog.go.cget("state"), "disabled")
click(dialog.list, 200, dialog._row_height * 0 + 8, press=False)
click(dialog.list, 200, dialog._row_height * 2 + 8, press=False)
check("rows toggle", len(dialog.selected), 2)
click(dialog.list, 200, dialog._row_height * 2 + 8, press=False)
check("row untoggles", len(dialog.selected), 1)
check("button text", (dialog.go.cget("text"), dialog.go.cget("state")), ("Import 1 recording", "normal"))
dialog._set_source(next(k for k, v in dialog._source_names.items() if v == "WhatsApp"))
check("source filter", ({r["source"] for r in dialog._shown}, len(dialog._shown)), ({"WhatsApp"}, 100))
dialog._set_range("This month")
check("date filter narrows", 0 < len(dialog._shown) < 100, True)
dialog._select(True)
n_month = len(dialog._shown)
check("select all only ticks what is listed", len(dialog.selected), n_month + 1)
dialog._select(False)
check("select none", len(dialog.selected), 1)
dialog._set_range("Any time")
dialog._set_source("All sources")
dialog.search.insert(0, "audio 19")
dialog._reset_and_render()
check("search", sorted(r["name"] for r in dialog._shown)[:2], ["WhatsApp Audio 119.ogg", "WhatsApp Audio 19.ogg"])
dialog.search.delete(0, "end")
dialog._reset_and_render()
rows = len(dialog._rows)
click(dialog.list, 200, rows * dialog._row_height + 6, press=False)
check("show more", len(dialog._rows), rows + dialog.PAGE_SIZE)
dialog._toggle(importer._same_path(fake[1]["path"]), True)
dialog._import()
pump(0.2)
check("on_import got the paths in order", got, [[fake[0]["path"], fake[1]["path"]]])
check("imported remembered without duplicates", app.data["imported"], [fake[1]["path"], fake[0]["path"]])
check("dialog closed", dialog.winfo_exists(), 0)

app.destroy()
print(f"{count - len(fails)} of {count} UI checks passed")
for f in fails:
    print("FAIL", f)
sys.exit(1 if fails else 0)
