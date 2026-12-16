"""Voice commands for Gist Flow: turn a dictated sentence into a change in the app's data.

There is no AI here. It is a small, predictable parser built from regular
expressions, written to cope with what Whisper produces (capitals, commas, a
trailing full stop, "3 p.m.", "December 18th").

    parse(text)            -> a command dict, or None when it is not a command
    apply(data, command)   -> changes ``data`` and returns a short confirmation
    handle(data, text)     -> both at once; None when it is not a command

``HELP`` lists example phrases to show in the UI. ``parse_date`` and
``parse_time`` are public because other parts of the app find them useful.

Command dicts all have an ``"action"`` key:

    add_task      title, project, maybe_project, due, priority, assignee
    set_status    task, status
    set_due       task, due            ("" clears it)
    set_priority  task, priority
    assign        task, assignee       ("" unassigns)
    move_task     task, project
    delete_task   task
    add_project   name
    add_event     title, date, time    (time is "HH:MM" or "")
    add_note      text
    unsupported   message              (understood, but deliberately not done by voice)
    multi         commands             (several commands in one sentence)

Dates are "YYYY-MM-DD" strings. ``task`` is the spoken description of the task
("the report"); ``apply`` finds the closest title, and "it" means the task the
previous command in the same sentence touched.
"""

from __future__ import annotations

import calendar
import random
import re
import time
from datetime import date, datetime, timedelta

import projects

HELP = [
    "Add task send the report to Northwind, due Friday, high priority",
    "Create a task call the supplier tomorrow, assign to Ada",
    "Remind me to renew the domain in 3 days",
    "Mark send the report as done",
    "Move call the supplier to in progress",
    "Set the due date of the budget review to 18 December",
    "Make the budget review high priority",
    "Assign the site visit to Sam",
    "Delete the task old invoices",
    "Create a project called Website redesign",
    "Add meeting with Sarah tomorrow at 3 pm",
    "Schedule dentist on Friday at 14:30",
    "Note: ask the bank about the transfer limit",
    "Add task book flights, then mark it as high priority",
]

# ------------------------------------------------------------------- dates
_WD_FULL = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_WD_ANY = (r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|"
           r"sat(?:urday)?|sun(?:day)?)")
_MON = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
        r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_N = (r"(?:\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
      r"(?:a )?couple(?: of)?|(?:a )?few)")
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "couple": 2, "few": 3}
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
           "nov": 11, "dec": 12}


def _date_pattern(weekday):
    """One big alternation matching every date phrase. ``weekday`` is the weekday sub-pattern to use."""
    part = r"(?: (?:morning|afternoon|evening|night))?"
    return "(?:" + "|".join((
        r"(?:the )?day after tomorrow",
        r"tomorrow" + part,
        r"today|tonight|this (?:morning|afternoon|evening)",
        r"(?:the )?end of (?:the )?day|eod|close of business",
        r"(?:the )?end of next week",
        r"(?:the )?end of (?:the |this )?week|eow",
        r"(?:the )?end of next month",
        r"(?:the )?end of (?:the |this )?month",
        r"(?:this |the )?weekend",
        r"next week|next month",
        rf"in {_N} (?:day|week|month)s?(?: time)?",
        rf"{_N} (?:day|week|month)s? from (?:now|today)",
        rf"{weekday} (?:next|this) week",
        rf"(?:next|this coming|this|coming) {weekday}",
        rf"{weekday},? (?:the )?{_DAY}(?: of)? {_MON}(?:,? \d{{4}})?",
        rf"{weekday},? {_MON} (?:the )?{_DAY}(?:,? \d{{4}})?",
        rf"{weekday}" + part,
        rf"(?:the )?{_DAY}(?: of)? {_MON}(?:,? \d{{4}})?",
        rf"{_MON} (?:the )?{_DAY}(?:,? \d{{4}})?",
        r"\d{4}-\d{1,2}-\d{1,2}",
        r"\d{1,2}/\d{1,2}(?:/\d{2,4})?",
        r"\d{1,2}-\d{1,2}-\d{2,4}",
        r"(?:the )?\d{1,2}(?:st|nd|rd|th)",
    )) + ")"


_DATE_ANY = _date_pattern(_WD_ANY)      # also "fri", "tues": only trusted after "due", "on", "by" ...
_DATE_SAFE = _date_pattern(_WD_FULL)    # full weekday names only: safe to spot anywhere in a sentence
_B, _E = r"(?<![\w/])", r"(?![\w/])"    # word-ish boundaries that also respect 18/12


def _number(word):
    word = word.strip().lower()
    if word.isdigit():
        return int(word)
    return _NUMBERS.get(word.replace("a ", "").replace(" of", ""), 1)


def _add_months(day, months):
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _month_end(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _day_month(day, month, year, today):
    """A day and month, in the given year or else the next time that date comes round."""
    try:
        if year:
            year = int(year)
            return date(year + 2000 if year < 100 else year, month, day)
        found = date(today.year, month, day)
        return found if found >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


def parse_date(text, today=None):
    """Turn a date phrase into a ``date``. Returns None when it is not one.

    Understands: today, tonight, tomorrow, the day after tomorrow; weekday names
    (the next one, never today); "this Friday"; "next Monday" (the Monday of
    next week); "Friday next week"; "next week" (its Monday); "next month" (its
    1st); "in 3 days", "in two weeks", "a week from now"; "end of week" (Friday),
    "end of next week", "end of month", "end of day"; "this weekend" (Saturday);
    "18 December", "18th of Dec 2027", "December 18th", "Friday 18 December";
    "18/12", "18/12/2026", "18-12-2026" (day first); "2026-12-18"; "the 18th".
    A date with no year means the next time it comes round.
    """
    today = today or date.today()
    t = " ".join(str(text).lower().replace(",", " ").split()).strip(" .!?;:")
    t = re.sub(r"^(?:on|by|due|for|before|until|this coming|coming)\s+", "", t)
    if not t or not re.fullmatch(_DATE_ANY, t):
        return None
    monday = today - timedelta(days=today.weekday())

    if "day after tomorrow" in t:
        return today + timedelta(days=2)
    if t.startswith("tomorrow"):
        return today + timedelta(days=1)
    if t in ("today", "tonight", "eod", "close of business") or t.startswith("this ") and t.split()[1] in (
            "morning", "afternoon", "evening") or "end of the day" in t or "end of day" in t:
        return today
    if "end of next week" in t:
        return monday + timedelta(days=11)
    if t == "eow" or re.fullmatch(r"(?:the )?end of (?:the |this )?week", t):
        friday = monday + timedelta(days=4)
        return friday if friday >= today else friday + timedelta(days=7)
    if "end of next month" in t:
        return _month_end(_add_months(today.replace(day=1), 1))
    if "end of" in t and "month" in t:
        return _month_end(today)
    if t.endswith("weekend"):
        return today + timedelta(days=(5 - today.weekday()) % 7)
    if t == "next week":
        return monday + timedelta(days=7)
    if t == "next month":
        return _add_months(today.replace(day=1), 1)

    m = re.fullmatch(rf"(?:in )?({_N}) (day|week|month)s?(?: time| from (?:now|today))?", t)
    if m:
        n, unit = _number(m.group(1)), m.group(2)
        return _add_months(today, n) if unit == "month" else today + timedelta(days=n * (7 if unit == "week" else 1))

    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?", t)
    if m:
        day, month = int(m.group(1)), int(m.group(2))
        if month > 12 >= day:                      # written month first
            day, month = month, day
        return _day_month(day, month, m.group(3), today) if 1 <= month <= 12 else None

    m = re.search(rf"(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({_MON})(?: (\d{{4}}))?$", t) or None
    if m:
        return _day_month(int(m.group(1)), _MONTHS[m.group(2)[:3]], m.group(3), today)
    m = re.search(rf"({_MON}) (?:the )?(\d{{1,2}})(?:st|nd|rd|th)?(?: (\d{{4}}))?$", t)
    if m:
        return _day_month(int(m.group(2)), _MONTHS[m.group(1)[:3]], m.group(3), today)

    m = re.fullmatch(rf"(next |this coming |this |coming )?({_WD_ANY})( (?:next|this) week)?"
                     r"(?: (?:morning|afternoon|evening|night))?", t)
    if m:
        weekday = _WEEKDAYS[m.group(2)[:3]]
        if (m.group(1) or "").strip() == "next" or (m.group(3) or "").strip() == "next week":
            return monday + timedelta(days=7 + weekday)
        if (m.group(3) or "").strip() == "this week":
            return monday + timedelta(days=weekday)
        return today + timedelta(days=(weekday - today.weekday()) % 7 or 7)

    m = re.fullmatch(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)", t)
    if m:
        day = int(m.group(1))
        try:
            return today.replace(day=day) if day >= today.day else _add_months(today.replace(day=1), 1).replace(day=day)
        except ValueError:
            return None
    return None


def nice_date(when, today=None):
    """"Fri 18 Dec", with the year when it is not this year. Accepts a date or "YYYY-MM-DD"."""
    today = today or date.today()
    if isinstance(when, str):
        when = date.fromisoformat(when)
    text = f"{when:%a} {when.day} {when:%b}"
    return text if when.year == today.year else f"{text} {when.year}"


# ------------------------------------------------------------------- times
_AP = r"\s?(?P<ap>[ap])\.?\s?m\b\.?"
_TIME_PATTERNS = [re.compile(p, re.I) for p in (
    r"\b(?P<word>noon|midday|midnight)\b",
    r"\b(?P<frac>half past|quarter past|quarter to)\s+(?P<h>\d{1,2})(?:" + _AP + r")?",
    r"(?<![\d:/.-])(?P<h>\d{1,2})(?:[:.](?P<m>[0-5]\d))?" + _AP,
    r"(?<![\d:/.-])(?P<h>\d{1,2})[:.](?P<m>[0-5]\d)(?![\d/])",
    r"(?<![\d:/.-])(?P<h>\d{1,2})\s?o['’]?\s?clock",
    r"(?<=\bat )(?P<h>\d{1,2})(?![\d:./-]|(?:st|nd|rd|th)\b|\s+(?:" + _MON + r")\b)\b",
    r"(?<=\bfrom )(?P<h>\d{1,2})(?=\s+(?:to|until|till)\s+\d)",
)]
_TIME_LEAD = re.compile(r"(?:\b(?:at|from|around|about|by|for|@)\s+)+$", re.I)
_TIME_TAIL = re.compile(r"\s+(?:in the (?P<part>morning|afternoon|evening)|at (?P<night>night))\b"
                        r"|\s*(?:to|until|till|-|–)\s*\d{1,2}(?:[:.]\d{2})?(?:\s?[ap]\.?\s?m\b\.?)?", re.I)


def _find_time(text):
    """Find the first clock time in ``text``. Returns ``("HH:MM", start, end)`` or None.

    The span covers the words that belong to it ("at", "in the morning", "to 4 pm").
    """
    best = None
    for pattern in _TIME_PATTERNS:
        m = pattern.search(text)
        if m and (best is None or m.start() < best.start()):
            best = m
    if not best:
        return None
    groups = best.groupdict()
    start, end = best.start(), best.end()
    lead = _TIME_LEAD.search(text[:start])
    if lead:
        start = lead.start()
    part = ""
    while True:                                   # "in the morning", and the end of a range
        tail = _TIME_TAIL.match(text, end)
        if not tail:
            break
        part = part or (tail.group("part") or tail.group("night") or "").lower()
        end = tail.end()

    if groups.get("word"):
        return ("00:00" if groups["word"].lower() == "midnight" else "12:00"), start, end
    hour, minute = int(groups["h"]), int(groups.get("m") or 0)
    frac = (groups.get("frac") or "").lower()
    if frac:
        minute = {"half past": 30, "quarter past": 15, "quarter to": 45}[frac]
        if frac == "quarter to":
            hour = (hour - 1) or 12
    ap = (groups.get("ap") or "").lower()
    context = text.lower()
    if ap:
        if hour > 12:
            ap = ""                                # "15 pm": trust the 24 hour number
        elif ap == "p" and hour < 12:
            hour += 12
        elif ap == "a" and hour == 12:
            hour = 0
    elif hour < 12 and not best.group("h").startswith("0"):
        if part in ("afternoon", "evening", "night") or (not part and re.search(
                r"\b(?:afternoon|evening|tonight|night)\b", context)):
            hour += 12
        elif part == "morning" or re.search(r"\bmorning\b", context):
            pass
        elif 1 <= hour <= 7:                       # "at 3" in a diary nearly always means 15:00
            hour += 12
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}", start, end


def parse_time(text):
    """Find a clock time in ``text`` and return it as "HH:MM", or None.

    Understands "3 pm", "3:30pm", "3.30 p.m.", "15:00", "noon", "midnight",
    "half past 3", "9 o'clock", "at 9 in the morning". A bare hour from 1 to 7
    is taken as the afternoon.
    """
    found = _find_time(str(text))
    return found[0] if found else None


# ------------------------------------------------------------- text helpers
_FILLER = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|hi|hello|so|um+|uh+|er+|well|right|alright|now|please|and|also|then|yeah|yes|"
    r"gist flow)\b[,.!]*\s+)+", re.I)
_POLITE = re.compile(
    r"^(?:(?:can|could|would|will) you (?:please |kindly |just )?|please |kindly |i(?:'d| would) like (?:you )?to |"
    r"i (?:want|need) you to |i want to |i need you to |let'?s |go ahead and |just )", re.I)
_THANKS = re.compile(r"[,.!\s]+(?:please|thanks|thank you|for me)[.!]*$", re.I)
_ARTICLES = r"(?:(?:a|an|the|my|our|new|another|quick|this|that)\s+)*"
_PRIORITY = r"(?:high(?:est)?|medium|low(?:est)?|urgent|top|normal|critical)"
_STATUS = (r"(?:not done|not started|not complete|in[ -]progress|in process|under ?way|on ?going|to[ -]?do|"
           r"complete|completed|finished|closed|resolved|done|doing|started|backlog|pending|incomplete|undone|open)")
_STATUS_WORDS = {"done": "Done", "complete": "Done", "completed": "Done", "finished": "Done", "closed": "Done",
                 "resolved": "Done", "doing": "In progress", "started": "In progress"}
_IT = {"it", "that", "this", "that one", "this one", "task", "that task", "this task", "the task", "them"}


def _clean(text):
    """Strip what Whisper and politeness add around a command."""
    text = str(text).replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"(?i)(?:^|(?<=\s))(?:um+|uh+|erm+)[,.]?(?:\s+|$)", "", text)   # hesitations, anywhere
    text = " ".join(text.split()).strip(" \t,;:-")
    for _ in range(4):
        before = text
        text = _FILLER.sub("", text)
        text = _POLITE.sub("", text)
        text = _THANKS.sub("", text)
        if text == before:
            break
    return text.strip(" ,;:").rstrip(".!?").strip()


def _tidy(text):
    """Clean a title or name: no stray punctuation, joining words or quotes at the ends."""
    text = " ".join(str(text).split())
    for _ in range(3):
        text = text.strip(" ,;:.-–!?")
        text = re.sub(r"^(?:and|that|called|named|titled)\s+", "", text, flags=re.I)
        text = re.sub(r"\s+(?:and|due)$", "", text, flags=re.I)
        if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
    return text.strip()


def _cap(text):
    return text[:1].upper() + text[1:] if text else text


def _name(text):
    """A person's name as spoken: "sarah jones." -> "Sarah Jones", "me" -> "Me"."""
    text = _tidy(re.sub(r"^(?:to|for)\s+", "", str(text).strip(), flags=re.I))
    return " ".join(w if w[:1].isupper() else w.capitalize() for w in text.split())


def _ref(text):
    """The words that identify a task: without "the task", quotes, or "called"."""
    text = _tidy(text)
    text = re.sub(rf"^{_ARTICLES}(?:(?:task|to-?do|item|card|ticket)\s+)?(?:(?:called|named|titled|about|for)\s+)?",
                  "", text, flags=re.I)
    text = re.sub(r"\s+(?:task|to-?do|item|card|ticket)$", "", text, flags=re.I)
    text = _tidy(text)
    return "it" if text.lower() in _IT or not text else text


def _status(word):
    word = word.lower().replace("-", " ")
    if word in _STATUS_WORDS:
        return _STATUS_WORDS[word]
    if word.replace(" ", "") in ("inprogress", "inprocess", "underway", "ongoing"):
        return "In progress"
    return "To do"


def _take_date(text, today, pattern=_DATE_SAFE):
    """Remove the last date phrase from ``text``. Returns ``(date or None, remaining text)``."""
    spots = list(re.finditer(rf"(?:{_B}(?:on|for|due|by|this coming)\s+)?{_B}({pattern}){_E}", text, re.I))
    for m in reversed(spots):
        found = parse_date(m.group(1), today)
        if found:
            return found, text[:m.start()] + " " + text[m.end():]
    return None, text


# ------------------------------------------------------ "add task" details
_PREP = re.compile(r"\b(?:to|in|into|on|under|for|within|inside)\b", re.I)
_PROJECT_TAIL = re.compile(r"^(?:to|in|into|on|under|for|within|inside)\s+(?:the\s+|my\s+|our\s+)?"
                           r"(?:project\s+(?:called\s+|named\s+)?(?P<a>.+)|(?P<b>.+?)\s+(?:project|list|board))$",
                           re.I)
_PROJECT_HEAD = re.compile(r"^(?:to|in|into|on|under|for)\s+(?:the\s+|my\s+|our\s+)?"
                           r"(?:project\s+(?P<a>[\w'&-]+)|(?P<b>.+?)\s+(?:project|list|board))\s*[:,\-]?\s+(?P<t>.+)$",
                           re.I)
_SEP = r"(?:^|[\s,;.]+)"
_DUE_KEYED = re.compile(
    rf"{_SEP}(?:(?:and\s+)?(?:that(?: is|'s)\s+|it(?: is|'s)\s+|which is\s+)?due(?:\s+date)?(?:\s+is)?"
    rf"(?:\s+(?:on|by|for))?|by|before|on|until)\s+(?P<d>{_DATE_ANY})$", re.I)
_DUE_FOR = re.compile(rf"{_SEP}for\s+(?P<d>{_DATE_SAFE})$", re.I)
_DUE_BARE = re.compile(rf"{_SEP}(?P<d>{_DATE_SAFE})$", re.I)
_DUE_BARE_STRICT = re.compile(r"(?:^|[\s,;.]+)(?P<d>today|tonight|tomorrow)$", re.I)
_PRIORITY_TAIL = re.compile(
    rf"{_SEP}(?:(?:with|at|as|and|make it|mark it|it's|it is|is)\s+)*(?:an?\s+)?"
    rf"(?:priority(?:\s+(?:is|of|as))?\s+(?P<a>{_PRIORITY})|(?P<b>{_PRIORITY})[\s-]+priority"
    rf"|(?:as|marked|it's|it is)\s+(?P<c>urgent))$", re.I)
_PRIORITY_BANG = re.compile(r"(?:^|\s)!(?P<a>high|medium|low|urgent)$", re.I)
_PERSON = r"[\w'.-]+(?:\s+[\w'.-]+)?"
_ASSIGN_TAIL = re.compile(
    rf"{_SEP}(?:(?:and\s+)?(?:assign(?:ed)?|give|delegate[sd]?)\s+(?:it\s+|this\s+|that\s+)?to|"
    rf"assignee(?:\s+is)?|owner(?:\s+is)?|owned by)\s+(?P<w>{_PERSON})$", re.I)
_ASSIGN_AT = re.compile(r"(?:^|\s)@(?P<w>[\w'.-]+)$")
_ASSIGN_FOR = re.compile(r"\s+for\s+(?P<w>[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?|me)$")
_TRAILING_TIME = re.compile(r"\s+(?:at|by)\s+[\w:.' ]{1,14}$", re.I)
_MAYBE_PROJECT = re.compile(r"^(?P<t>.+)\s+(?:to|in|into|under)\s+(?:the\s+|my\s+)?"
                            r"(?P<n>[^\s,.;:]+(?:\s+[^\s,.;:]+){0,2})$", re.I)


def _take_project(text):
    """Split off a trailing "... in the X project" / "... to project X". Returns (rest, name) or None."""
    for m in reversed(list(_PREP.finditer(text))):
        tail = _PROJECT_TAIL.match(text[m.start():])
        if tail:
            name = _tidy(tail.group("a") or tail.group("b"))
            if name and len(name.split()) <= 5:
                return text[:m.start()], name
    return None


def parse_task_text(text, today=None, loose=True):
    """Pull the details out of the words that describe a new task.

    "send the report to the Northwind project due Friday, high priority, assign to Ada"
    gives ``{"title": "Send the report", "project": "Northwind", "due": "2026-12-18",
    "priority": "High", "assignee": "Ada", "maybe_project": None}``.

    ``loose`` (right for speech) also reads a bare trailing weekday as the due
    date and "for Ada" as the assignee. Typed text should pass ``loose=False``,
    which needs "due", "by" or "on" before a date (today/tomorrow excepted) and
    also accepts "!high" and "@ada".

    ``maybe_project`` is set when the text ends in "to X" / "in X" without the
    word "project": ``{"name": "X", "title": "..."}``. ``apply`` uses it only
    when a project with that name exists.
    """
    today = today or date.today()
    original = rest = " ".join(str(text).split())
    out = {"title": "", "project": None, "maybe_project": None, "due": "", "priority": None, "assignee": ""}
    time_words = ""

    head = _PROJECT_HEAD.match(rest)
    if head:
        out["project"], rest = _cap(_tidy(head.group("a") or head.group("b"))), head.group("t")

    for _ in range(8):
        rest = rest.rstrip(" ,;:.-–!?")
        rest = re.sub(r"\s+(?:and|with|also)$", "", rest, flags=re.I)
        if not out["project"]:
            found = _take_project(rest)
            if found:
                rest, out["project"] = found[0], _cap(found[1])
                continue
        if not out["due"]:
            patterns = [_DUE_KEYED] + ([_DUE_FOR, _DUE_BARE] if loose else [_DUE_BARE_STRICT])
            m = next((m for m in (p.search(rest) for p in patterns) if m), None)
            when = parse_date(m.group("d"), today) if m else None
            if when:
                out["due"], rest = when.isoformat(), rest[:m.start()]
                continue
        if not out["priority"]:
            m = _PRIORITY_TAIL.search(rest) or (None if loose else _PRIORITY_BANG.search(rest))
            if m:
                word = next(g for g in m.groupdict().values() if g)
                out["priority"], rest = projects.normal_priority(word), rest[:m.start()]
                continue
        if not out["assignee"]:
            m = _ASSIGN_TAIL.search(rest) or (_ASSIGN_FOR.search(rest) if loose else _ASSIGN_AT.search(rest))
            if m and not parse_date(m.group("w"), today) and m.group("w").lower() not in ("the", "a", "an"):
                out["assignee"], rest = _name(m.group("w")), rest[:m.start()]
                continue
        if not time_words:                         # "... tomorrow at 3 pm": keep the time in the title
            m = _TRAILING_TIME.search(rest)
            if m and _find_time(m.group(0)) and not _tidy(m.group(0)[_find_time(m.group(0))[2]:]):
                time_words, rest = " " + m.group(0).strip(), rest[:m.start()]
                continue
        break

    title = _tidy(rest)
    who = re.match(r"for\s+([A-Z][\w'-]+)\s+to\s+(?=\w)", title)   # "add task for Sam to inspect the meter"
    if who and not out["assignee"]:
        out["assignee"], title = who.group(1), title[who.end():]
    title = re.sub(r"^(?:to|for)[\s,]+(?=\w)", "", title, flags=re.I)  # "add a task to call John"
    if not title:
        title = _tidy(original)
    out["title"] = _cap(title + time_words)
    maybe = _MAYBE_PROJECT.match(title) if not out["project"] else None
    if maybe:
        out["maybe_project"] = {"name": _tidy(maybe.group("n")), "title": _cap(_tidy(maybe.group("t")) + time_words)}
    return out


# ------------------------------------------------------------ single command
def _re(pattern):
    return re.compile(pattern, re.I)


_R_NOTE = _re(rf"^(?:(?:take|make|add|create|write|save|jot|leave|new)\s+(?:down\s+)?{_ARTICLES}note"
              r"(?:\s+(?:to self|to myself|that says|saying|that|called|titled|down))?"
              r"|note\s+to\s+(?:self|myself)|note\s+down|note\s+that|quick\s+note|note)\b\s*[:,.\-–]*\s*(?P<t>.+)$")
_R_CLEAR_DUE = _re(r"^(?:remove|clear|delete|drop|unset)\s+(?:the\s+)?(?:due date|deadline|date)\s+"
                   r"(?:from|of|on|for)\s+(?P<r>.+)$")
_R_TASK = _re(rf"^(?:add|create|new|make|put|log|write)\s+{_ARTICLES}(?:(?P<p>{_PRIORITY})(?:[\s-]+priority)?\s+)?"
              r"(?:task|to-?do|to do|action item|action|item)\b(?:\s+(?:called|named|titled|that says|saying))?"
              r"\s*[:,.\-–]*\s*(?P<t>.+)$")
_R_TASK_SHORT = _re(r"^(?:task|to-?do)\s*[:,.\-–]*\s+(?P<t>.+)$")
_EVENT_KIND = (r"(?P<k>event|meeting|appointment|call|reminder|session|catch[- ]?up|lunch|dinner|breakfast|"
               r"interview|standup|stand-up|demo|workshop)")
_R_EVENT = _re(rf"^(?:add|create|new|make|schedule|book|set up|setup|put|plan|arrange|organi[sz]e)\s+{_ARTICLES}"
               rf"{_EVENT_KIND}\b(?:\s+(?:called|named|titled))?\s*[:,.\-–]*\s*(?P<t>.*)$")
_R_EVENT_BARE = _re(rf"^(?:(?:i|we)(?: have|'ve got| got)\s+|there(?:'s| is)\s+)?{_ARTICLES}"
                    r"(?P<k>meeting|appointment|call|lunch|dinner|breakfast|interview)\s+"
                    r"(?P<t>(?:with|about|at|on|for|regarding)\b.+)$")
_R_CALENDAR = _re(r"^(?:add|put|schedule|book)\s+(?P<t>.+?)\s+(?:to|in|on|into)\s+(?:my|the|our)\s+"
                  r"(?:calendar|diary|schedule)\b(?P<u>.*)$")
_R_SCHEDULE = _re(r"^schedule\s+(?P<t>.+)$")
_R_PROJECT = _re(rf"^(?:create|add|new|make|start|open|set up)\s+{_ARTICLES}project\b"
                 r"(?:\s+(?:called|named|titled|for))?\s*[:,.\-–]*\s*(?P<n>.+)$")
_R_PROJECT_END = _re(rf"^(?:create|add|make|start|set up)\s+{_ARTICLES}(?P<n>.+?)\s+project$")
_R_REMIND = _re(r"^remind me\s+(?:to|about|that)\s+(?P<t>.+)$")
_R_DELETE = _re(r"^(?:delete|remove|trash|bin|erase|scrap|get rid of|cancel|drop)\s+(?P<r>.+)$")
_R_UNASSIGN = _re(r"^(?:unassign|un-assign)\s+(?P<r>.+)$")
_R_ASSIGN = _re(r"^(?:re-?assign|assign|give|delegate|hand over|hand)\s+(?P<r>.+?)\s+to\s+(?P<w>.+)$")
_R_DUE_OF = _re(rf"^(?:set|change|update|make|move|put)\s+(?:the\s+)?(?:due date|deadline|due)\s+(?:of|for|on)\s+"
                rf"(?P<r>.+?)[\s,]+(?:(?:to|as|for|is|at)\s+)?(?P<d>{_DATE_ANY})$")
_R_DUE_OF_IS = _re(rf"^(?:the\s+)?(?:due date|deadline)\s+(?:of|for|on)\s+(?P<r>.+?)\s+(?:is|to)\s+"
                   rf"(?P<d>{_DATE_ANY})$")
_R_DUE_SET = _re(rf"^(?:set|make|mark|change)\s+(?P<r>.+?)\s+(?:as\s+|to be\s+|to\s+)?due\s+(?:on\s+|by\s+|for\s+)?"
                 rf"(?P<d>{_DATE_ANY})$")
_R_DUE_IS = _re(rf"^(?P<r>.+?)\s+is\s+(?:now\s+)?due\s+(?:on\s+|by\s+)?(?P<d>{_DATE_ANY})$")
_R_RESCHEDULE = _re(rf"^(?:reschedule|postpone|push back|push|delay|defer|move|bump)\s+(?P<r>.+?)\s+"
                    rf"(?:to|until|till|for)\s+(?P<d>{_DATE_ANY})$")
_R_PRIORITY_OF = _re(rf"^(?:set|change|update|make|put)\s+(?:the\s+)?priority\s+(?:of|for|on)\s+(?P<r>.+?)[\s,]+"
                     rf"(?:to|as|at)\s+(?P<p>{_PRIORITY})$")
_R_PRIORITY = _re(rf"^(?:set|change|update|make|mark|flag|put)\s+(?P<r>.+?)\s+(?:(?:as|to|at|a|an)\s+)*"
                  rf"(?:(?P<p>{_PRIORITY})\s+priority|(?P<q>high|medium|low|urgent))$")
_R_PRIORITY_IS = _re(rf"^(?P<r>.+?)\s+is\s+(?:an?\s+)?(?:(?P<p>{_PRIORITY})\s+priority|(?P<q>urgent))$")
_R_PRIORITISE = _re(r"^(?:prioriti[sz]e|escalate)\s+(?P<r>.+)$")
_R_MOVE_PROJECT = _re(r"^(?:move|transfer|shift|put)\s+(?P<r>.+?)\s+(?:to|into|under|in)\s+(?:the\s+|my\s+)?"
                      r"(?:project\s+(?P<a>.+)|(?P<b>.+?)\s+(?:project|list|board))$")
_R_STATUS = _re(rf"^(?:mark|set|move|put|change|update|make|flag|tick|check|switch)\s+(?:off\s+)?"
                r"(?:(?:the\s+)?status\s+(?:of|for)\s+)?(?P<r>.+?)\s+"
                rf"(?:(?:as|to|into|in|back to|back in|is)\s+)?(?P<s>{_STATUS})$")
_R_DONE = _re(r"^(?:complete|finish|close|resolve|tick off|check off|cross off|done with|finished|completed)\s+"
              r"(?P<r>.+)$")
_R_I_DID = _re(r"^(?:i|we)(?:'ve| have)?\s+(?:just\s+|already\s+)?(?:finished|completed|done)\s+(?P<r>.+)$")
_R_START = _re(r"^(?:start|begin|commence|resume)\s+(?:work(?:ing)?\s+on\s+|on\s+)?(?P<r>.+)$")
_R_WORKING = _re(r"^(?:i'm|i am|we're|we are)\s+(?:now\s+)?(?:working on|starting|doing)\s+(?P<r>.+)$")
_R_REOPEN = _re(r"^(?:re-?open|undo|uncheck|untick|restart)\s+(?P<r>.+)$")
_R_IS_STATUS = _re(rf"^(?P<r>.+?)\s+(?:is|is now|has been|are|was)\s+(?:marked\s+(?:as\s+)?)?(?P<s>{_STATUS})$")


def _event(kind, rest, today):
    """Build an add_event command from the words after "add meeting ..."."""
    rest = re.sub(r"\b(?:to|in|on|into)\s+(?:my|the|our)\s+(?:calendar|diary|schedule)\b", " ", rest, flags=re.I)
    clock = ""
    found = _find_time(rest)
    if found:
        clock, rest = found[0], rest[:found[1]] + " " + rest[found[2]:]
    when, rest = _take_date(rest, today)
    if not when:
        when, rest = _take_date(rest, today, _DATE_ANY) if re.search(r"\b(?:on|next|this)\s+\w+\s*$", rest) else (
            None, rest)
    title = _tidy(re.sub(r"^(?:for|to|about|called|named)\s+(?=\w)", "", _tidy(rest), flags=re.I)
                  if kind in ("event", "reminder", "") else rest)
    if kind not in ("event", "reminder", ""):
        if not title:
            title = kind
        elif re.match(r"(?:with|about|regarding|re|for|on|to|at)\b", title, re.I):
            title = f"{kind} {title}"
    if not title:
        title = kind or "Event"
    return {"action": "add_event", "title": _cap(title), "date": (when or today).isoformat(), "time": clock}


def _parse_one(text, today):
    """Parse one cleaned command. Returns a command dict or None."""
    m = _R_NOTE.match(text)
    if m and _tidy(m.group("t")):
        return {"action": "add_note", "text": _cap(m.group("t").strip())}

    m = _R_CLEAR_DUE.match(text)
    if m:
        return {"action": "set_due", "task": _ref(m.group("r")), "due": ""}

    m = _R_TASK.match(text) or _R_TASK_SHORT.match(text)
    if m:
        fields = parse_task_text(m.group("t"), today)
        if m.groupdict().get("p") and not fields["priority"]:
            fields["priority"] = projects.normal_priority(m.group("p"))
        return {"action": "add_task", **fields}

    m = _R_EVENT.match(text)
    if m:
        return _event(m.group("k").lower(), m.group("t"), today)
    m = _R_CALENDAR.match(text)
    if m:
        return _event("", m.group("t") + " " + m.group("u"), today)
    m = _R_EVENT_BARE.match(text)                   # "meeting with Sarah tomorrow at 3 pm", no verb
    if m and (_find_time(m.group("t")) or _take_date(m.group("t"), today)[0]):
        return _event(m.group("k").lower(), m.group("t"), today)

    m = _R_PROJECT.match(text) or _R_PROJECT_END.match(text)
    if m and _tidy(m.group("n")):
        return {"action": "add_project", "name": _cap(re.sub(r"^(?:the|a|an)\s+", "", _tidy(m.group("n")), flags=re.I))}

    m = _R_REMIND.match(text)
    if m:
        if _find_time(m.group("t")):                # a time makes it a calendar reminder
            return _event("reminder", m.group("t"), today)
        return {"action": "add_task", **parse_task_text(m.group("t"), today)}

    m = _R_DELETE.match(text)
    if m:
        target = _tidy(m.group("r"))
        plain = re.sub(rf"^{_ARTICLES}", "", target, flags=re.I)
        is_task = re.match(r"(?:task|to-?do)\b", plain, re.I) or re.search(r"\b(?:task|to-?do)$", plain, re.I)
        if not is_task:
            if re.match(r"project\b", plain, re.I) or re.search(r"\bproject$", plain, re.I):
                return {"action": "unsupported",
                        "message": "Projects can only be deleted on the Projects page, to keep that deliberate"}
            if re.match(r"(?:event|meeting|appointment|note)\b", plain, re.I):
                kind = "Notes" if plain.lower().startswith("note") else "Calendar"
                return {"action": "unsupported", "message": f"That can only be deleted on the {kind} page"}
        return {"action": "delete_task", "task": _ref(target)}

    m = _R_UNASSIGN.match(text)
    if m:
        return {"action": "assign", "task": _ref(m.group("r")), "assignee": ""}
    m = _R_ASSIGN.match(text)
    if m:
        return {"action": "assign", "task": _ref(m.group("r")), "assignee": _name(m.group("w"))}

    for pattern in (_R_DUE_OF, _R_DUE_OF_IS, _R_DUE_SET, _R_DUE_IS, _R_RESCHEDULE):
        m = pattern.match(text)
        when = parse_date(m.group("d"), today) if m else None
        if when:
            return {"action": "set_due", "task": _ref(m.group("r")), "due": when.isoformat()}

    m = _R_PRIORITY_OF.match(text)
    if m:
        return {"action": "set_priority", "task": _ref(m.group("r")),
                "priority": projects.normal_priority(m.group("p"))}

    m = _R_MOVE_PROJECT.match(text)
    if m:
        return {"action": "move_task", "task": _ref(m.group("r")), "project": _cap(_tidy(m.group("a") or m.group("b")))}

    m = _R_STATUS.match(text)
    if m:
        return {"action": "set_status", "task": _ref(m.group("r")), "status": _status(m.group("s"))}

    m = _R_PRIORITY.match(text) or _R_PRIORITY_IS.match(text)
    if m:
        return {"action": "set_priority", "task": _ref(m.group("r")),
                "priority": projects.normal_priority(m.group("p") or m.group("q"))}
    m = _R_PRIORITISE.match(text)
    if m:
        return {"action": "set_priority", "task": _ref(m.group("r")), "priority": "High"}

    for pattern, status in ((_R_DONE, "Done"), (_R_I_DID, "Done"), (_R_REOPEN, "To do"), (_R_WORKING, "In progress"),
                            (_R_START, "In progress")):
        m = pattern.match(text)
        if m:
            return {"action": "set_status", "task": _ref(m.group("r")), "status": status}

    m = _R_IS_STATUS.match(text)
    if m:
        return {"action": "set_status", "task": _ref(m.group("r")), "status": _status(m.group("s"))}

    m = _R_SCHEDULE.match(text)
    if m:
        return _event("", m.group("t"), today)
    return None


# ---------------------------------------------------- several in a sentence
_SPLIT = re.compile(r"(\s*[.!?;]+\s+(?:(?:and\s+)?then\s+|and\s+|also\s+)?"
                    r"|,?\s+(?:and\s+then|then|after\s+that|and\s+also|also|and)\s+|,\s+)", re.I)
_STRONG = re.compile(r"[.!?;]|\b(?:then|after\s+that|also)\b", re.I)
_VERB = re.compile(r"^(?:add|create|make|new|schedule|book|mark|move|set|change|delete|remove|assign|reassign|"
                   r"complete|finish|start|remind me|note|take a note|put|reschedule|postpone|prioriti[sz]e|"
                   r"unassign|reopen|close|give)\b", re.I)


def _split(text, today):
    """Cut a sentence into commands at "then", "and" and sentence breaks.

    A cut is only made when what follows is itself a command; otherwise the
    words stay part of the command before them ("note buy milk and eggs").
    After a note, only an explicit "then"/full stop plus a command verb cuts.
    """
    pieces = _SPLIT.split(text)
    segments, current = [], pieces[0]
    for sep, nxt in zip(pieces[1::2], pieces[2::2]):
        candidate = _clean(nxt)
        strong = bool(_STRONG.search(sep))
        is_command = bool(candidate) and _parse_one(candidate, today) is not None
        in_note = bool(_R_NOTE.match(_clean(current)))
        cut = is_command and (strong or not in_note) and (strong and not in_note or bool(_VERB.match(candidate)))
        if cut and _clean(current):
            segments.append(current)
            current = nxt
        else:
            current += sep + nxt
    segments.append(current)
    return segments


def parse(text, today=None):
    """Parse dictated text. Returns a command dict, or None when it is not a command.

    Several commands in one go ("add task X then mark it done") come back as
    ``{"action": "multi", "commands": [...]}``.
    """
    today = today or date.today()
    text = _clean(text or "")
    if not text:
        return None
    commands = []
    for segment in _split(text, today):
        command = _parse_one(_clean(segment), today)
        if command is None:
            if not commands:
                return None                        # the first part must be a command
            continue
        commands.append(command)
    if not commands:
        return None
    return commands[0] if len(commands) == 1 else {"action": "multi", "commands": commands}


# -------------------------------------------------------------------- apply
def affects(command):
    """Which pages a command changes: a set drawn from "projects", "calendar", "notes"."""
    if not command:
        return set()
    if command["action"] == "multi":
        return set().union(*(affects(c) for c in command["commands"]))
    return {"add_event": {"calendar"}, "add_note": {"notes"}, "unsupported": set()}.get(command["action"],
                                                                                         {"projects"})


def _exact_project(data, name):
    """A project whose name is (all but) exactly ``name``; used for "to X" without the word project."""
    return projects.find_project(data, name, cutoff=0.88)


def _lookup(data, command, context, prefer_open=True):
    """Find the task a command talks about. Returns (project, task) or None."""
    ref = command.get("task", "")
    if ref == "it":
        task = context.get("task")
        project = projects.project_of(data, task) if task else None
        return (project, task) if project else None
    found = projects.find_task(data, ref, prefer_open=prefer_open)
    if found:
        context["task"] = found[1]
    return found


def _missing(command):
    if command.get("task") == "it":
        return "Say which task you mean"
    return f"Couldn't find a task matching \"{command.get('task', '')}\""


def _apply_one(data, command, today, context):
    action = command["action"]
    projects.ensure(data)

    if action == "unsupported":
        return command["message"]

    if action == "add_task":
        fields = dict(command)
        project, created = None, False
        if fields.get("project"):
            project = projects.find_project(data, fields["project"], cutoff=0.8)
            if not project:
                project, created = projects.add_project(data, fields["project"]), True
        elif fields.get("maybe_project"):
            project = _exact_project(data, fields["maybe_project"]["name"])
            if project:                             # "... to Northwind": the rest is the real title
                inner = parse_task_text(fields["maybe_project"]["title"], today)
                fields["title"] = inner["title"]
                for key in ("due", "priority", "assignee"):
                    fields[key] = fields.get(key) or inner[key]
        project = project or projects.current_project(data)
        task = projects.add_task(data, fields["title"], project, due=fields.get("due", ""),
                                 priority=fields.get("priority") or "Medium", assignee=fields.get("assignee", ""))
        context["task"] = task
        message = f"Added \"{task['title']}\" to {project['name']}" + (" (new project)" if created else "")
        if task["due"]:
            message += f", due {nice_date(task['due'], today)}"
        if fields.get("priority"):
            message += f", {task['priority'].lower()} priority"
        if task["assignee"]:
            message += f", for {task['assignee']}"
        return message

    if action == "add_project":
        existing = _exact_project(data, command["name"])
        if existing:
            projects.set_current_project(data, existing)
            return f"Project \"{existing['name']}\" already exists"
        project = projects.add_project(data, command["name"])
        projects.set_current_project(data, project)
        return f"Created project \"{project['name']}\""

    if action == "add_event":
        data.setdefault("events", []).append(
            {"id": f"e{int(time.time() * 1000)}{len(data['events']) % 10}", "date": command["date"],
             "time": command.get("time", ""), "title": command["title"], "reminded": False})
        when = nice_date(command["date"], today)
        if command["date"] == today.isoformat():
            when = "today"
        elif command["date"] == (today + timedelta(days=1)).isoformat():
            when = f"tomorrow, {when}"
        return f"Added \"{command['title']}\" to the calendar, {when}" + (
            f" at {command['time']}" if command.get("time") else "")

    if action == "add_note":
        body = command["text"]
        words = body.split()
        title = " ".join(words[:7]).rstrip(".,") + ("..." if len(words) > 7 else "")
        now = datetime.now().isoformat(timespec="seconds")
        data.setdefault("notes_list", []).append(
            {"id": f"n{int(time.time() * 1000)}{random.randint(10, 99)}", "title": title, "body": body,
             "created": now, "updated": now, "quick": True})
        return f"Saved note \"{title}\""

    # everything below works on an existing task
    found = _lookup(data, command, context, prefer_open=not (action == "set_status" and command["status"] != "Done"))
    if action == "assign" and not found and command.get("assignee"):
        # "assign Ada to the site visit": the task and the person are the other way round
        swapped = projects.find_task(data, command["assignee"])
        if swapped:
            found, command = swapped, {**command, "assignee": _name(command["task"])}
            context["task"] = found[1]
    if not found:
        return _missing(command)
    project, task = found
    title = f"\"{task['title']}\""

    if action == "set_status":
        status = command["status"]
        if not projects.set_status(task, status):
            return f"{title} is already {'done' if status == 'Done' else status.lower()}"
        return {"Done": f"Marked {title} as done", "In progress": f"Moved {title} to In progress",
                "To do": f"Moved {title} back to To do"}[status]
    if action == "set_due":
        projects.set_due(task, command["due"])
        return f"{title} is now due {nice_date(command['due'], today)}" if command["due"] else (
            f"Removed the due date from {title}")
    if action == "set_priority":
        projects.set_priority(task, command["priority"])
        return f"Set {title} to {task['priority'].lower()} priority"
    if action == "assign":
        projects.assign(task, command["assignee"])
        return f"Assigned {title} to {task['assignee']}" if task["assignee"] else f"Unassigned {title}"
    if action == "move_task":
        target = projects.find_project(data, command["project"], cutoff=0.8)
        created = target is None
        target = projects.move_task(data, task, target or command["project"])
        return f"Moved {title} to {target['name']}" + (" (new project)" if created else "")
    if action == "delete_task":
        projects.delete_task(data, task)
        context.pop("task", None)
        return f"Deleted {title} from {project['name']}"
    return "That command isn't supported yet"


def apply(data, command, today=None):
    """Carry out a parsed command on the app's data and return a short confirmation.

    Never raises for an ordinary miss: it returns a message such as
    ``Couldn't find a task matching "..."``. Several commands give one line each.
    The caller saves the data and refreshes the pages (see ``affects``).
    """
    today = today or date.today()
    if not command:
        return "That isn't a command I know"
    context = {}
    commands = command["commands"] if command["action"] == "multi" else [command]
    return "\n".join(_apply_one(data, c, today, context) for c in commands)


def handle(data, text, today=None):
    """Parse and apply in one call. Returns the confirmation, or None if ``text`` is not a command."""
    command = parse(text, today)
    return apply(data, command, today) if command else None
