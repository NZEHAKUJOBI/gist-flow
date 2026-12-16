"""Gist Flow visual identity: "paper and ink".

Warm paper surfaces, near-black ink, one pine-green accent, a serif for headings and
figures, hairline rules instead of boxes. Every colour is a (light, dark) pair that
customtkinter switches between. Other modules import these names; keep them.
"""

# --------------------------------------------------------------------------- colours
INK = ("#1d1b18", "#efeae0")            # text
MUTED = ("#6b665c", "#a39d90")          # secondary text, idle icons
PAGE = ("#f7f4ee", "#171613")           # window background (the paper)
SIDEBAR = ("#efebe2", "#11100e")        # navigation column
CARD = ("#fdfcf9", "#1f1e1a")           # a sheet lying on the paper: editors, inputs, panels
BORDER = ("#ddd7ca", "#35332d")         # hairlines and field outlines
ACCENT = ("#17594a", "#2e9273")         # pine green: primary actions, selection, links
ACCENT_HOVER = ("#0f4336", "#38a685")
ACCENT_SOFT = ("#dde9e2", "#1f3a31")    # selected rows, chosen day
RED = ("#c23b22", "#e2573d")            # recording and destructive actions only
RED_HOVER = ("#a02f1a", "#c9452c")
GREEN = ("#2f7d4f", "#6fc48d")          # success text

# Added with the redesign (safe for other modules to use).
FAINT = ("#e9e4d9", "#282620")          # hover fill, quiet controls, dropdown fields
NAV_ACTIVE = ("#e2dccf", "#26241f")     # the current page in the sidebar
ON_ACCENT = ("#ffffff", "#ffffff")      # text and icons on ACCENT or RED fills
ACCENT_OFF = ("#a8beb6", "#2a4a40")     # a primary button that cannot be used yet
AMBER = ("#a3620a", "#e0a84a")          # warnings, the full stop in the logo
RADIUS = 6                              # buttons and fields
RADIUS_CARD = 8                         # sheets
SPACE = (4, 8, 12, 16, 24, 32)          # the spacing scale used throughout

# The floating bar is always dark, whatever the appearance setting.
BAR_BG, BAR_LINE, BAR_TEXT, BAR_DIM = "#1d1b18", "#4b473f", "#f3efe6", "#a39d90"
BAR_BUTTON, BAR_RED, BAR_OK, BAR_WARN, BAR_NOTE = "#3a372f", "#e2573d", "#8fd3b9", "#f2a895", "#e0a84a"

# Logo colours.
LOGO_TILE, LOGO_MARK, LOGO_DOT = (23, 89, 74), (247, 244, 238), (240, 180, 76)
LOGO_VERSION = "2"                      # bump when make_icon() changes; saved icons are then redrawn

# --------------------------------------------------------------------------- fonts
# First family that is installed wins; all of these ship with Windows 11, and the last
# entry of each list is on every Windows since Vista.
FONT_CHOICES = {
    "display": [("Sitka Display Semibold", "normal"), ("Sitka Heading Semibold", "normal"),
                ("Georgia", "bold"), ("Segoe UI", "bold")],
    "serif": [("Sitka Display", "normal"), ("Sitka Text", "normal"), ("Georgia", "normal"), ("Segoe UI", "normal")],
    "ui": [("Segoe UI Variable Text", "normal"), ("Segoe UI", "normal")],
    "figure": [("Segoe UI Variable Display Light", "normal"), ("Segoe UI Light", "normal"),
               ("Segoe UI", "normal")],
    "ui_bold": [("Segoe UI Variable Text Semibold", "normal"), ("Segoe UI Semibold", "normal"),
                ("Segoe UI", "bold")],
    "mono": [("Cascadia Mono", "normal"), ("Consolas", "normal"), ("Courier New", "normal")],
}


def pick_fonts(families):
    """Map each role in FONT_CHOICES to the first (family, weight) present in `families`."""
    have = set(families)
    return {role: next((c for c in choices if c[0] in have), choices[-1])
            for role, choices in FONT_CHOICES.items()}


# --------------------------------------------------------------------------- icons
ICON_NAMES = ("home", "mic", "note", "calendar", "book", "bolt", "sliders", "projects", "spark", "plus",
              "close", "check", "search", "copy", "trash", "arrow_right", "chevron_left", "chevron_right",
              "folder", "upload", "record", "stop", "clock", "wave", "key")
_masks = {}


def _icon_mask(name):
    """One line icon on a 24-unit grid, drawn large (stroke 1.7 units, round caps) as an alpha mask."""
    from PIL import Image, ImageDraw

    if name in _masks:
        return _masks[name]
    S = 16
    w = round(1.7 * S)
    im = Image.new("L", (24 * S, 24 * S), 0)
    d = ImageDraw.Draw(im)

    def line(*pts, closed=False):
        q = [(x * S, y * S) for x, y in (list(pts) + ([pts[0]] if closed else []))]
        d.line(q, fill=255, width=w, joint="curve")
        for x, y in q:
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)

    def box(x0, y0, x1, y1):
        return (x0 * S - w / 2, y0 * S - w / 2, x1 * S + w / 2, y1 * S + w / 2)

    def rect(x0, y0, x1, y1, r=2.0, fill=None):
        d.rounded_rectangle(box(x0, y0, x1, y1), r * S + w / 2, outline=255, width=w, fill=fill)

    def circle(cx, cy, r, fill=None):
        d.ellipse(box(cx - r, cy - r, cx + r, cy + r), outline=255, width=w, fill=fill)

    def arc(x0, y0, x1, y1, a, b):
        d.arc(box(x0, y0, x1, y1), a, b, fill=255, width=w)

    if name == "home":
        line((3.5, 11), (12, 4), (20.5, 11))
        line((6, 9.5), (6, 20), (18, 20), (18, 9.5))
        line((10, 20), (10, 14.5), (14, 14.5), (14, 20))
    elif name == "mic":
        rect(9, 3, 15, 14, 3)
        arc(5.5, 5, 18.5, 17.5, 0, 180)
        line((5.5, 11.2), (5.5, 11.3))
        line((18.5, 11.2), (18.5, 11.3))
        line((12, 17.5), (12, 21))
        line((8.5, 21), (15.5, 21))
    elif name == "note":
        rect(5, 3, 19, 21, 2)
        line((8.5, 8), (15.5, 8))
        line((8.5, 12), (15.5, 12))
        line((8.5, 16), (12.5, 16))
    elif name == "calendar":
        rect(3.5, 5, 20.5, 20.5, 2.5)
        line((3.5, 10), (20.5, 10))
        line((8, 3), (8, 6.5))
        line((16, 3), (16, 6.5))
    elif name == "book":
        line((12, 7), (9, 5), (3, 5), (3, 18), (9, 18), (12, 20), (15, 18), (21, 18), (21, 5), (15, 5), closed=True)
        line((12, 7), (12, 20))
    elif name == "bolt":
        line((13, 3), (5, 13.5), (11.5, 13.5), (10.5, 21), (19, 10), (12.5, 10), closed=True)
    elif name == "sliders":
        for y, x in ((6.5, 15), (12, 8.5), (17.5, 14)):
            line((4, y), (20, y))
            circle(x, y, 2.1, fill=0)
    elif name == "projects":
        rect(3.5, 4, 8, 19, 1.2)
        rect(10, 4, 14.5, 12.5, 1.2)
        rect(16.5, 4, 20.5, 16, 1.2)
    elif name == "spark":
        line((12, 3), (14, 10), (21, 12), (14, 14), (12, 21), (10, 14), (3, 12), (10, 10), closed=True)
    elif name == "plus":
        line((12, 5), (12, 19))
        line((5, 12), (19, 12))
    elif name == "close":
        line((6, 6), (18, 18))
        line((18, 6), (6, 18))
    elif name == "check":
        line((4.5, 12.5), (9.5, 17.5), (19.5, 6.5))
    elif name == "search":
        circle(10.5, 10.5, 6)
        line((15.2, 15.2), (20.5, 20.5))
    elif name == "copy":
        rect(4, 4, 14.5, 14.5, 2)
        d.rounded_rectangle(box(9.5 - 1.6, 9.5 - 1.6, 20, 20), 2 * S, fill=0)
        rect(9.5, 9.5, 20, 20, 2)
    elif name == "trash":
        line((4, 7), (20, 7))
        line((6.5, 7), (7.5, 20.5), (16.5, 20.5), (17.5, 7))
        line((9.5, 7), (9.5, 4), (14.5, 4), (14.5, 7))
    elif name == "arrow_right":
        line((4, 12), (20, 12))
        line((14, 6), (20, 12), (14, 18))
    elif name == "chevron_left":
        line((14.5, 5.5), (8, 12), (14.5, 18.5))
    elif name == "chevron_right":
        line((9.5, 5.5), (16, 12), (9.5, 18.5))
    elif name == "folder":
        line((3, 5.5), (3, 19.5), (21, 19.5), (21, 8.5), (12, 8.5), (10, 5.5), closed=True)
    elif name == "upload":
        line((12, 15.5), (12, 4))
        line((7, 9), (12, 4), (17, 9))
        line((4, 15.5), (4, 20), (20, 20), (20, 15.5))
    elif name == "record":
        d.ellipse((5.5 * S, 5.5 * S, 18.5 * S, 18.5 * S), fill=255)
    elif name == "stop":
        d.rounded_rectangle((6 * S, 6 * S, 18 * S, 18 * S), 2 * S, fill=255)
    elif name == "clock":
        circle(12, 12, 8.5)
        line((12, 7), (12, 12), (15.5, 14))
    elif name == "wave":
        for x, h in ((4, 3), (8, 7), (12, 10), (16, 5.5), (20, 2.5)):
            line((x, 12 - h), (x, 12 + h))
    elif name == "key":
        rect(3, 6, 21, 18, 2.5)
        for x in (7, 12, 17):
            line((x, 10.5), (x, 10.6))
        line((8, 14.5), (16, 14.5))
    else:
        circle(12, 12, 7)
    _masks[name] = im
    return im


def icon_image(name, px, color):
    """A `px` square RGBA picture of icon `name` in hex `color`. See ICON_NAMES."""
    from PIL import Image

    rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    out = Image.new("RGBA", (px, px), rgb + (0,))
    out.putalpha(_icon_mask(name).resize((px, px), Image.LANCZOS))
    return out
