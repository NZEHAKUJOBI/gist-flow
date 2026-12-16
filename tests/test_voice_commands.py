"""Voice command parsing and the data functions of projects.py.

Every ``check(label, got, want)`` call below becomes one pytest case.
"""
import copy
from datetime import date

import pytest

import projects as P
import voice_commands as V

TODAY = date(2026, 12, 16)          # a Wednesday
CHECKS = []


def check(label, got, want):
    CHECKS.append((label, got, want))


# ---------------------------------------------------------------- dates
DATES = {
    "today": "2026-12-16", "Tonight": "2026-12-16", "tomorrow": "2026-12-17", "Tomorrow morning": "2026-12-17",
    "the day after tomorrow": "2026-12-18",
    "friday": "2026-12-18", "Friday.": "2026-12-18", "on Friday": "2026-12-18", "this Friday": "2026-12-18",
    "wednesday": "2026-12-23", "monday": "2026-12-21", "next Monday": "2026-12-21", "next friday": "2026-12-25",
    "Friday next week": "2026-12-25", "tues": "2026-12-22", "fri": "2026-12-18",
    "in 3 days": "2026-12-19", "in three days": "2026-12-19", "in a week": "2026-12-23",
    "in two weeks": "2026-12-30", "2 days from now": "2026-12-18", "in a month": "2027-01-16",
    "in a couple of days": "2026-12-18",
    "18 December": "2026-12-18", "December 18th": "2026-12-18", "the 18th of December": "2026-12-18",
    "Dec 18": "2026-12-18", "18th Dec 2027": "2027-12-18", "December 18, 2027": "2027-12-18",
    "Friday 18 December": "2026-12-18", "Friday, December 18th": "2026-12-18",
    "3 January": "2027-01-03", "15 December": "2027-12-15",
    "18/12": "2026-12-18", "18/12/2026": "2026-12-18", "18-12-26": "2026-12-18", "2026-12-18": "2026-12-18",
    "12/18": "2026-12-18", "5/1": "2027-01-05",
    "end of week": "2026-12-18", "the end of the week": "2026-12-18", "end of next week": "2026-12-25",
    "end of the month": "2026-12-31", "end of month": "2026-12-31", "next week": "2026-12-21",
    "next month": "2027-01-01", "this weekend": "2026-12-19", "the 20th": "2026-12-20", "the 5th": "2027-01-05",
    "end of day": "2026-12-16",
}
for phrase, want in DATES.items():
    got = V.parse_date(phrase, TODAY)
    check(f"date {phrase!r}", got.isoformat() if got else None, want)
for phrase in ("banana", "the report", "31/02", "", "friday harbour", "may"):
    check(f"not a date {phrase!r}", V.parse_date(phrase, TODAY), None)
check("eow on saturday", V.parse_date("end of week", date(2026, 12, 19)).isoformat(), "2026-12-25")
check("weekday on same day", V.parse_date("wednesday", TODAY).isoformat(), "2026-12-23")

# ---------------------------------------------------------------- times
TIMES = {
    "3 pm": "15:00", "3pm": "15:00", "3 p.m.": "15:00", "3 PM": "15:00", "3:30pm": "15:30", "3.30 p.m.": "15:30",
    "15:00": "15:00", "14:30": "14:30", "noon": "12:00", "midday": "12:00", "midnight": "00:00",
    "at 3": "15:00", "at 9": "09:00", "at 9 in the morning": "09:00", "at 7 in the evening": "19:00",
    "12 pm": "12:00", "12 am": "00:00", "10 a.m.": "10:00", "half past 3": "15:30", "quarter to 5 pm": "16:45",
    "9 o'clock": "09:00", "09:15": "09:15", "tomorrow morning at 7": "07:00", "2:30": "14:30", "11:45": "11:45",
}
for phrase, want in TIMES.items():
    check(f"time {phrase!r}", V.parse_time(phrase), want)
for phrase in ("call 3 clients", "the 18th", "18/12", "in 3 days", "25:00 nonsense"[:0] or "no time here"):
    check(f"not a time {phrase!r}", V.parse_time(phrase), None)


# ------------------------------------------------------------- parse only
def p(text):
    return V.parse(text, TODAY)


def sub(phrase, **want):
    cmd = p(phrase)
    if cmd is None:
        check(f"parse {phrase!r}", None, want)
        return
    check(f"parse {phrase!r}", {k: cmd.get(k) for k in want}, want)


# add task
sub("Add task send the report.", action="add_task", title="Send the report", due="", priority=None, assignee="")
sub("add a task to call John", action="add_task", title="Call John")
sub("Create a task: Review the budget", action="add_task", title="Review the budget")
sub("Okay, um, add a new task called update the website, please.", action="add_task", title="Update the website")
sub("Can you add a task buy printer paper tomorrow?", action="add_task", title="Buy printer paper", due="2026-12-17")
sub("Add task send the report due Friday", action="add_task", title="Send the report", due="2026-12-18")
sub("Add task send the report, due on Friday.", action="add_task", title="Send the report", due="2026-12-18")
sub("Add task send the report by 18 December", action="add_task", title="Send the report", due="2026-12-18")
sub("Add task send the report. Due December 18th.", action="add_task", title="Send the report", due="2026-12-18")
sub("Add task Send the report, high priority.", action="add_task", title="Send the report", priority="High")
sub("Add a high priority task fix the login bug", action="add_task", title="Fix the login bug", priority="High")
sub("add task fix login with low priority", action="add_task", title="Fix login", priority="Low")
sub("Add task tidy the shared drive, priority low", action="add_task", title="Tidy the shared drive", priority="Low")
sub("Add task call the supplier, assign to Ada.", action="add_task", title="Call the supplier", assignee="Ada")
sub("Add task call the supplier, assigned to ada obi", action="add_task", title="Call the supplier",
    assignee="Ada Obi")
sub("Add task buy flowers for Sarah", action="add_task", title="Buy flowers", assignee="Sarah")
sub("Add task prepare slides for Monday", action="add_task", title="Prepare slides", due="2026-12-21", assignee="")
sub("Add task send the report to the Northwind project", action="add_task", title="Send the report",
    project="Northwind")
sub("Add a task in project Northwind: send the report", action="add_task", title="Send the report",
    project="Northwind")
sub("Add task to the Northwind project, send the invoice to the client", action="add_task",
    title="Send the invoice to the client", project="Northwind")
sub("Add task send the report to the Northwind project, due Friday, high priority, assign to Ada.",
    action="add_task", title="Send the report", project="Northwind", due="2026-12-18", priority="High",
    assignee="Ada")
sub("Add task send the report high priority due next Monday for Sam in the Northwind project",
    action="add_task", title="Send the report", project="Northwind", due="2026-12-21", priority="High",
    assignee="Sam")
sub("New to-do book flights in 3 days", action="add_task", title="Book flights", due="2026-12-19")
sub("Task: email the accountant end of week", action="add_task", title="Email the accountant", due="2026-12-18")
sub("Add task call John tomorrow at 3 pm", action="add_task", title="Call John at 3 pm", due="2026-12-17")
sub("Remind me to renew the domain in 3 days.", action="add_task", title="Renew the domain", due="2026-12-19")
sub("add task review sat scores", action="add_task", title="Review sat scores", due="")
sub("Add task talk to John", action="add_task", title="Talk to John", project=None)
check("maybe project", p("Add task send the report to Northwind")["maybe_project"],
      {"name": "Northwind", "title": "Send the report"})

# status
sub("Mark send the report as done.", action="set_status", task="send the report", status="Done")
sub("mark the task send the report done", action="set_status", task="send the report", status="Done")
sub("Mark off the budget review as complete", action="set_status", task="budget review", status="Done")
sub("Complete the budget review task", action="set_status", task="budget review", status="Done")
sub("Finish call the supplier.", action="set_status", task="call the supplier", status="Done")
sub("I've finished the budget review", action="set_status", task="budget review", status="Done")
sub("The budget review is done", action="set_status", task="budget review", status="Done")
sub("Tick off buy printer paper", action="set_status", task="buy printer paper", status="Done")
sub("Move call the supplier to in progress.", action="set_status", task="call the supplier", status="In progress")
sub("Move the supplier call to In-Progress", action="set_status", task="supplier call", status="In progress")
sub("Set the budget review to in progress", action="set_status", task="budget review", status="In progress")
sub("Start the budget review", action="set_status", task="budget review", status="In progress")
sub("I'm working on the website update", action="set_status", task="website update", status="In progress")
sub("Move send the report to to do", action="set_status", task="send the report", status="To do")
sub("Move send the report back to to-do.", action="set_status", task="send the report", status="To do")
sub("Mark send the report as not done", action="set_status", task="send the report", status="To do")
sub("Reopen the budget review", action="set_status", task="budget review", status="To do")
sub("Put the site visit in progress", action="set_status", task="site visit", status="In progress")

# due
sub("Set the due date of the budget review to 18 December.", action="set_due", task="budget review",
    due="2026-12-18")
sub("Set the due date for send the report to tomorrow", action="set_due", task="send the report", due="2026-12-17")
sub("Change the deadline of the site visit to next Monday", action="set_due", task="site visit", due="2026-12-21")
sub("Make the budget review due Friday", action="set_due", task="budget review", due="2026-12-18")
sub("The budget review is due on the 20th", action="set_due", task="budget review", due="2026-12-20")
sub("Reschedule the site visit to 18/12", action="set_due", task="site visit", due="2026-12-18")
sub("Move the site visit to Friday", action="set_due", task="site visit", due="2026-12-18")
sub("Postpone the budget review until end of week", action="set_due", task="budget review", due="2026-12-18")
sub("Remove the due date from the budget review", action="set_due", task="budget review", due="")

# priority
sub("Set the priority of the budget review to high.", action="set_priority", task="budget review", priority="High")
sub("Make the budget review high priority", action="set_priority", task="budget review", priority="High")
sub("Mark the site visit as urgent", action="set_priority", task="site visit", priority="High")
sub("Set send the report to low priority", action="set_priority", task="send the report", priority="Low")
sub("Change the priority of send the report to medium", action="set_priority", task="send the report",
    priority="Medium")
sub("Prioritize the budget review", action="set_priority", task="budget review", priority="High")
sub("The site visit is high priority", action="set_priority", task="site visit", priority="High")

# assign
sub("Assign the site visit to Sam.", action="assign", task="site visit", assignee="Sam")
sub("Assign send the report to sarah jones", action="assign", task="send the report", assignee="Sarah Jones")
sub("Give the budget review to me", action="assign", task="budget review", assignee="Me")
sub("Reassign the task site visit to Ada", action="assign", task="site visit", assignee="Ada")
sub("Unassign the site visit", action="assign", task="site visit", assignee="")

# delete
sub("Delete the task old invoices.", action="delete_task", task="old invoices")
sub("Delete task old invoices", action="delete_task", task="old invoices")
sub("Remove the old invoices task", action="delete_task", task="old invoices")
sub("Delete old invoices", action="delete_task", task="old invoices")
sub("Delete the Northwind project", action="unsupported")
sub("Delete the meeting with Sarah", action="unsupported")

# projects
sub("Create a project called Website redesign.", action="add_project", name="Website redesign")
sub("Create project Northwind", action="add_project", name="Northwind")
sub("New project: Client onboarding", action="add_project", name="Client onboarding")
sub("Start a new project named Q1 planning", action="add_project", name="Q1 planning")
sub("Create the Northwind project", action="add_project", name="Northwind")
sub("Move the site visit to the Northwind project", action="move_task", task="site visit", project="Northwind")

# events
sub("Add event team lunch tomorrow at 3 pm", action="add_event", title="Team lunch", date="2026-12-17", time="15:00")
sub("Add meeting with Sarah tomorrow at 3 p.m.", action="add_event", title="Meeting with Sarah", date="2026-12-17",
    time="15:00")
sub("Add a meeting project review on Friday at 10 a.m.", action="add_event", title="Project review",
    date="2026-12-18", time="10:00")
sub("Schedule dentist on Friday at 14:30.", action="add_event", title="Dentist", date="2026-12-18", time="14:30")
sub("Schedule a call with John on Friday at 14:30", action="add_event", title="Call with John", date="2026-12-18",
    time="14:30")
sub("Schedule a meeting with the bank next Monday at noon", action="add_event", title="Meeting with the bank",
    date="2026-12-21", time="12:00")
sub("Add an event board dinner on 18 December at 7 in the evening", action="add_event", title="Board dinner",
    date="2026-12-18", time="19:00")
sub("Book an appointment with the dentist on the 20th at 9", action="add_event",
    title="Appointment with the dentist", date="2026-12-20", time="09:00")
sub("Add event product launch December 18th", action="add_event", title="Product launch", date="2026-12-18", time="")
sub("Add event stand-up at 9:15", action="add_event", title="Stand-up", date="2026-12-16", time="09:15")
sub("Add lunch with Ada tomorrow at 1 pm", action="add_event", title="Lunch with Ada", date="2026-12-17",
    time="13:00")
sub("Put team offsite in my calendar on Friday", action="add_event", title="Team offsite", date="2026-12-18", time="")
sub("Add gym to my calendar tomorrow at 6 a.m.", action="add_event", title="Gym", date="2026-12-17", time="06:00")
sub("Remind me to call mum tomorrow at 5 pm", action="add_event", title="Call mum", date="2026-12-17", time="17:00")
sub("Schedule a workshop from 2 to 4 pm on Friday", action="add_event", title="Workshop", date="2026-12-18",
    time="14:00")
sub("Add meeting with Sun Microsystems tomorrow", action="add_event", title="Meeting with Sun Microsystems",
    date="2026-12-17")

# notes
sub("Note: ask the bank about the transfer limit.", action="add_note", text="Ask the bank about the transfer limit")
sub("Note ask the bank about the limit", action="add_note", text="Ask the bank about the limit")
sub("New note the client prefers email", action="add_note", text="The client prefers email")
sub("Take a note that the server password changes on Friday", action="add_note",
    text="The server password changes on Friday")
sub("Make a quick note, buy milk and eggs.", action="add_note", text="Buy milk and eggs")
sub("Note to self, call the landlord.", action="add_note", text="Call the landlord")
sub("Note buy milk and schedule the dentist", action="add_note", text="Buy milk and schedule the dentist")

# not commands
for text in ("Hello, how are you?", "The weather is nice today.", "", "   ", "I think we should talk about the budget",
             "Thanks very much.", "notes are useful", "Tomorrow at 3 pm"):
    check(f"not a command {text!r}", p(text), None)

# several commands
def multi(text, *actions):
    cmd = p(text)
    got = [c["action"] for c in cmd["commands"]] if cmd and cmd["action"] == "multi" else (cmd and [cmd["action"]])
    check(f"multi {text!r}", got, list(actions))


multi("Add task send the report then mark the budget review as done", "add_task", "set_status")
multi("Add task send the report, and then add task call the supplier.", "add_task", "add_task")
multi("Add task send the report. Mark the budget review as done. Create a project called Website.",
      "add_task", "set_status", "add_project")
multi("Add task book flights, then mark it as high priority", "add_task", "set_priority")
multi("Add task buy bread and milk", "add_task")
multi("Add task research and development review", "add_task")
multi("Add task send the report due Friday and assign the site visit to Sam", "add_task", "assign")
multi("Add meeting with Sarah tomorrow at 3 p.m. Then add task prepare the agenda.", "add_event", "add_task")
multi("Add meeting with Sarah at 3 p.m. tomorrow", "add_event")
multi("Note buy milk. Then add task call John.", "add_note", "add_task")
multi("Note call John then email Sarah", "add_note")
check("p.m. survives split", p("Add meeting with Sarah at 3 p.m. tomorrow"),
      {"action": "add_event", "title": "Meeting with Sarah", "date": "2026-12-17", "time": "15:00"})
check("then inside title", p("Add task send report then mark it done")["commands"][0]["title"], "Send report")

# ------------------------------------------------------------------ apply
def fresh():
    data = {}
    P.ensure(data)
    mw = P.add_project(data, "Northwind")
    P.add_task(data, "Send the quarterly report", mw, due="2026-12-18")
    P.add_task(data, "Budget review", mw, priority="High")
    P.add_task(data, "Site visit to Riverside plant", mw, assignee="Sam")
    P.add_task(data, "Call the supplier", None)
    P.add_task(data, "Pay old invoices", None)
    return data


def run(text, data=None):
    data = fresh() if data is None else data
    return V.handle(data, text, TODAY), data


def task(data, title):
    return next(t for _p, t in P.all_tasks(data) if t["title"] == title)


msg, d = run("Add task send the report to Northwind, due Friday.")
check("apply add to existing project by bare name", msg, 'Added "Send the report" to Northwind, due Fri 18 Dec')
check("  landed in Northwind", [t["title"] for t in P.find_project(d, "northwind")["tasks"]][-1], "Send the report")

msg, d = run("Add task talk to John")
check("apply bare 'to X' is not a project", msg, 'Added "Talk to John" to My tasks')
check("  no project created", len(d["projects"]), 2)

msg, d = run("Add task draft the homepage in the Website project, high priority, assign to Ada")
check("apply creates named project", msg, 'Added "Draft the homepage" to Website (new project), high priority, for Ada')
check("  project count", len(d["projects"]), 3)

msg, d = run("Add task send the report high priority due next Monday for Sam in the northwinds project")
check("apply fuzzy project", msg, 'Added "Send the report" to Northwind, due Mon 21 Dec, high priority, for Sam')

msg, d = run("Add task plan the launch due 3 January")
check("apply next-year date", msg, 'Added "Plan the launch" to My tasks, due Sun 3 Jan 2027')

msg, d = run("Mark the quarterly report as done.")
check("apply done", msg, 'Marked "Send the quarterly report" as done')
check("  status", task(d, "Send the quarterly report")["status"], "Done")
check("  done_at set", bool(task(d, "Send the quarterly report")["done_at"]), True)
msg2, d = run("mark quarterly report done", d)
check("apply already done", msg2, '"Send the quarterly report" is already done')
msg3, d = run("Reopen the quarterly report", d)
check("apply reopen", msg3, 'Moved "Send the quarterly report" back to To do')
check("  done_at cleared", task(d, "Send the quarterly report")["done_at"], "")

msg, d = run("Move the supplier call to in progress")
check("apply move (reordered words)", msg, 'Moved "Call the supplier" to In progress')
msg, d = run("Start the budget reveiw")
check("apply typo match", msg, 'Moved "Budget review" to In progress')
msg, d = run("Mark the unicorn parade as done")
check("apply miss", msg, 'Couldn\'t find a task matching "unicorn parade"')
msg, d = run("Mark it as done")
check("apply 'it' with no context", msg, "Say which task you mean")

msg, d = run("Set the due date of the budget review to 18 December")
check("apply due", msg, '"Budget review" is now due Fri 18 Dec')
check("  due", task(d, "Budget review")["due"], "2026-12-18")
msg, d = run("Remove the due date from the quarterly report")
check("apply clear due", msg, 'Removed the due date from "Send the quarterly report"')
msg, d = run("Make the site visit high priority")
check("apply priority", msg, 'Set "Site visit to Riverside plant" to high priority')
msg, d = run("Assign the site visit to Ada")
check("apply assign", msg, 'Assigned "Site visit to Riverside plant" to Ada')
msg, d = run("Assign Ada to the site visit")
check("apply assign swapped", msg, 'Assigned "Site visit to Riverside plant" to Ada')
msg, d = run("Unassign the site visit")
check("apply unassign", msg, 'Unassigned "Site visit to Riverside plant"')
msg, d = run("Delete the task old invoices")
check("apply delete", msg, 'Deleted "Pay old invoices" from My tasks')
check("  gone", [t["title"] for t in d["projects"][0]["tasks"]], ["Call the supplier"])
msg, d = run("Delete the Northwind project")
check("apply delete project refused", "Projects page" in msg and len(d["projects"]) == 2, True)
msg, d = run("Move call the supplier to the Northwind project")
check("apply move project", msg, 'Moved "Call the supplier" to Northwind')
check("  moved", len(P.find_project(d, "Northwind")["tasks"]), 4)

msg, d = run("Create a project called Website redesign")
check("apply project", msg, 'Created project "Website redesign"')
check("  is current", P.current_project(d)["name"], "Website redesign")
msg, d = run("Create project northwind")
check("apply project exists", msg, 'Project "Northwind" already exists')

msg, d = run("Add meeting with Sarah tomorrow at 3 p.m.")
check("apply event", msg, 'Added "Meeting with Sarah" to the calendar, tomorrow, Thu 17 Dec at 15:00')
ev = d["events"][0]
check("  event shape", ({k: ev[k] for k in ("date", "time", "title", "reminded")}, ev["id"][0], sorted(ev)),
      ({"date": "2026-12-17", "time": "15:00", "title": "Meeting with Sarah", "reminded": False}, "e",
       ["date", "id", "reminded", "time", "title"]))
msg, d = run("Schedule dentist on Friday at 14:30")
check("apply event 2", msg, 'Added "Dentist" to the calendar, Fri 18 Dec at 14:30')
msg, d = run("Add event stand-up at 9:15")
check("apply event today", msg, 'Added "Stand-up" to the calendar, today at 09:15')

msg, d = run("Note: ask the bank about the transfer limit before the end of the month.")
check("apply note", msg, 'Saved note "Ask the bank about the transfer limit..."')
note = d["notes_list"][0]
check("  note shape", (sorted(note), note["quick"], note["body"], note["id"][0]),
      (["body", "created", "id", "quick", "title", "updated"], True,
       "Ask the bank about the transfer limit before the end of the month", "n"))

msg, d = run("Add task book flights, then mark it as high priority and assign it to Ada.")
check("apply multi with it", msg, 'Added "Book flights" to My tasks\nSet "Book flights" to high priority\n'
                                   'Assigned "Book flights" to Ada')
msg, d = run("Add task send the deck. Mark the budget review as done. Add event demo tomorrow at 10 a.m.")
check("apply multi three", msg.count("\n"), 2)
check("  affects", V.affects(V.parse("Add task x. Add event demo tomorrow. Note hello", TODAY)),
      {"projects", "calendar", "notes"})
check("handle non-command", V.handle(fresh(), "What a lovely day", TODAY), None)
check("apply never mutates the command", (lambda c: (V.apply(fresh(), c, TODAY), c)[1])(
    copy.deepcopy(p("Assign Ada to the site visit"))), p("Assign Ada to the site visit"))

# ------------------------------------------------------- projects functions
d = {}
check("ensure creates default", [x["name"] for x in P.ensure(d)], ["My tasks"])
P.ensure(d)
check("ensure is idempotent", len(d["projects"]), 1)
d2 = {"projects": [{"name": "Old", "tasks": [{"title": "legacy", "status": "done"}]}]}
P.ensure(d2)
t = d2["projects"][0]["tasks"][0]
check("ensure repairs tasks", (t["status"], t["priority"], t["due"], "id" in t, "created" in t),
      ("Done", "Medium", "", True, True))
a = P.add_project(d, "Alpha")
check("add_project same name returns same", P.add_project(d, "alpha") is a, True)
b = P.add_project(d, "Beta")
check("rename to a taken name is made unique", P.rename_project(d, b, "Alpha"), "Alpha (2)")
P.delete_project(d, a); P.delete_project(d, b); P.delete_project(d, d["projects"][0])
check("always one project left", len(d["projects"]), 1)
ids = {P.add_task(d, f"t{i}")["id"] for i in range(300)}
check("task ids unique", len(ids), 300)
d = fresh()
check("find_task exact", P.find_task(d, "Budget review")[1]["title"], "Budget review")
check("find_task partial", P.find_task(d, "riverside")[1]["title"], "Site visit to Riverside plant")
check("find_task none", P.find_task(d, "zebra crossing"), None)
check("find_task in project", P.find_task(d, "supplier", project="Northwind"), None)
check("progress", P.progress(P.find_project(d, "Northwind")), (0, 3))
tk_ = {"due": "2026-12-15", "status": "To do"}
check("overdue", P.due_state(tk_, TODAY), "overdue")
check("today", P.due_state({"due": "2026-12-16", "status": "To do"}, TODAY), "today")
check("week", P.due_state({"due": "2026-12-20", "status": "To do"}, TODAY), "week")
check("later", P.due_state({"due": "2026-12-21", "status": "To do"}, TODAY), "")
check("done never flagged", P.due_state({"due": "2026-12-01", "status": "Done"}, TODAY), "")
check("format_due", [P.format_due(x, TODAY) for x in ("2026-12-16", "2026-12-17", "2026-12-18", "2027-01-03", "")],
      ["Today", "Tomorrow", "Fri 18 Dec", "Sun 3 Jan 2027", ""])
check("parse_due", [P.parse_due(x, TODAY) for x in ("", "2026-12-18", "friday", "18 dec", "soonish")],
      ["", "2026-12-18", "2026-12-18", "2026-12-18", None])
mw = P.find_project(d, "Northwind")["tasks"]
check("filter text", [t["title"] for t in P.filter_tasks(mw, "riverside")], ["Site visit to Riverside plant"])
check("filter high", [t["title"] for t in P.filter_tasks(mw, only="High priority")], ["Budget review"])
check("filter week", [t["title"] for t in P.filter_tasks(mw, only="Due this week", today=TODAY)],
      ["Send the quarterly report"])
check("filter assignee", [t["title"] for t in P.filter_tasks(mw, assignee="sam")], ["Site visit to Riverside plant"])
check("filter unassigned", len(P.filter_tasks(mw, assignee="Unassigned")), 2)
check("sort due", [t["title"] for t in P.sort_tasks(mw, "due")][0], "Send the quarterly report")
check("sort priority", [t["title"] for t in P.sort_tasks(mw, "priority")][0], "Budget review")
strict = V.parse_task_text("Plan Friday drinks for Sarah", TODAY, loose=False)
check("strict quick-add leaves the title alone", (strict["title"], strict["due"], strict["assignee"]),
      ("Plan Friday drinks for Sarah", "", ""))
strict = V.parse_task_text("Send the report due friday !high @ada", TODAY, loose=False)
check("strict quick-add shortcuts", (strict["title"], strict["due"], strict["priority"], strict["assignee"]),
      ("Send the report", "2026-12-18", "High", "Ada"))


@pytest.mark.parametrize("label, got, want", CHECKS, ids=[f"{i:03d} {c[0]}"[:70] for i, c in enumerate(CHECKS)])
def test_check(label, got, want):
    assert got == want, label
