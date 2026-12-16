"""Messy, speech-recogniser-style phrasings and whole spoken sessions.

Every ``check(label, got, want)`` call below becomes one pytest case.
"""
from datetime import date

import pytest

import projects as P
import voice_commands as V

TODAY = date(2026, 12, 16)          # a Wednesday
CHECKS = []


def check(label, got, want):
    CHECKS.append((label, got, want))


def sub(phrase, **want):
    cmd = V.parse(phrase, TODAY)
    check(f"parse {phrase!r}", None if cmd is None else {k: cmd.get(k) for k in want}, want)


def actions(phrase):
    cmd = V.parse(phrase, TODAY)
    if cmd is None:
        return None
    return [c["action"] for c in cmd["commands"]] if cmd["action"] == "multi" else [cmd["action"]]


# ---- tasks
sub("Add a task. Send the report to the client by Friday.", action="add_task", title="Send the report to the client",
    due="2026-12-18")
sub("Add task, send the report, due Friday, high priority.", action="add_task", title="Send the report",
    due="2026-12-18", priority="High")
sub("Add a task to send the invoice to Northwind by the end of the month.", action="add_task",
    title="Send the invoice to Northwind", due="2026-12-31")
sub("Add a new task: follow up with Ada about the generator quote, due next Friday.", action="add_task",
    title="Follow up with Ada about the generator quote", due="2026-12-25", assignee="")
sub("Add urgent task fix the payment page", action="add_task", title="Fix the payment page", priority="High")
sub("Add task Call John at 3 PM tomorrow.", action="add_task", title="Call John at 3 PM", due="2026-12-17")
sub("I need you to add a task for the electricity audit.", action="add_task", title="The electricity audit")
sub("Add task for Sam to inspect the meter", action="add_task", title="Inspect the meter", assignee="Sam")
sub("Add task pay salaries on the 25th", action="add_task", title="Pay salaries", due="2026-12-25")
sub("Add task submit tax return before 31/01", action="add_task", title="Submit tax return", due="2027-01-31")
sub("Add task water the plants every day", action="add_task", title="Water the plants every day", due="")
sub('Add task: "Call Mum"', action="add_task", title="Call Mum")
sub("add task check in at 12", action="add_task", title="Check in at 12", due="")
sub("ADD TASK SEND THE REPORT DUE FRIDAY", action="add_task", title="SEND THE REPORT", due="2026-12-18")
sub("  add   task   send the report  ,  due   friday  ", action="add_task", title="Send the report", due="2026-12-18")
sub("Uh, okay, so add a task to, um, call the bank tomorrow.", action="add_task", due="2026-12-17")
sub("Could you please create a to-do, renew the licence, due in two weeks, thanks.", action="add_task",
    title="Renew the licence", due="2026-12-30")
sub("Remind me about the board pack on Monday", action="add_task", title="The board pack", due="2026-12-21")
sub("Add a low-priority task archive last year's files", action="add_task", title="Archive last year's files",
    priority="Low")

# ---- status / fields
sub("Mark the electricity audit task as completed.", action="set_status", task="electricity audit", status="Done")
sub("The electricity audit is finished.", action="set_status", task="electricity audit", status="Done")
sub("Set electricity audit to done.", action="set_status", task="electricity audit", status="Done")
sub("Done with the electricity audit.", action="set_status", task="electricity audit", status="Done")
sub("Move the electricity audit into doing.", action="set_status", task="electricity audit", status="In progress")
sub("Change the status of the electricity audit to in progress.", action="set_status", task="electricity audit",
    status="In progress")
sub("We're working on the electricity audit.", action="set_status", task="electricity audit", status="In progress")
sub("Update the electricity audit to high priority.", action="set_priority", task="electricity audit",
    priority="High")
sub("Set priority of electricity audit to high", action="set_priority", task="electricity audit", priority="High")
sub("Change the due date for the electricity audit to the 20th of December.", action="set_due",
    task="electricity audit", due="2026-12-20")
sub("Push the electricity audit to next week.", action="set_due", task="electricity audit", due="2026-12-21")
sub("Due date of electricity audit is Friday.", action="set_due", task="electricity audit", due="2026-12-18")
sub("Assign the electricity audit to me.", action="assign", task="electricity audit", assignee="Me")
sub("Delete the electricity audit.", action="delete_task", task="electricity audit")
sub("Remove task electricity audit", action="delete_task", task="electricity audit")

# ---- projects
sub("Create a new project called Northwind Audit Tool.", action="add_project", name="Northwind Audit Tool")
sub("Make a project for the office move", action="add_project", name="Office move")
sub("Add a project Northwind.", action="add_project", name="Northwind")

# ---- events
sub("Add a meeting tomorrow at 3 PM with the Northwind team.", action="add_event",
    title="Meeting with the Northwind team", date="2026-12-17", time="15:00")
sub("Schedule a meeting with Jordan for Friday at 2 PM.", action="add_event", title="Meeting with Jordan",
    date="2026-12-18", time="14:00")
sub("Schedule meeting on the 18th of December at 10.30 a.m. about the audit.", action="add_event",
    title="Meeting about the audit", date="2026-12-18", time="10:30")
sub("Set up a call with the client next Tuesday at 11.", action="add_event", title="Call with the client",
    date="2026-12-22", time="11:00")
sub("Add event: Christmas party, December 24th, 6 PM.", action="add_event", title="Christmas party",
    date="2026-12-24", time="18:00")
sub("Add an event tomorrow.", action="add_event", title="Event", date="2026-12-17", time="")
sub("Meeting with Sarah tomorrow at 3 pm", action="add_event", title="Meeting with Sarah", date="2026-12-17",
    time="15:00")
sub("I have a meeting with Sarah tomorrow at 3 pm", action="add_event", title="Meeting with Sarah",
    date="2026-12-17", time="15:00")
sub("Put a reminder in my calendar to pay rent on the 1st at 9 a.m.", action="add_event", title="Pay rent",
    date="2027-01-01", time="09:00")
sub("Remind me to take the bins out tonight at 8", action="add_event", title="Take the bins out", date="2026-12-16",
    time="20:00")

# ---- notes
sub("New note. The generator needs servicing in January.", action="add_note",
    text="The generator needs servicing in January")
sub("Add a note saying the client wants weekly updates.", action="add_note", text="The client wants weekly updates")

# ---- not commands, or nothing to do
for phrase in ("Add task", "Schedule", "Delete", "Electricity audit, high priority.", "Write this down, the wifi "
               "password is blue horse.", "Call John tomorrow", "We should probably start soon I think, yeah"):
    check(f"not a command {phrase!r}", V.parse(phrase, TODAY), None)

# ---- several in one breath
check("three tasks, commas", actions("Add task buy milk, add task buy eggs, add task buy bread."),
      ["add_task"] * 3)
check("project then task", actions("Create project Office Move and add task book the movers to the Office Move "
                                   "project due Friday"), ["add_project", "add_task"])
check("task, event, note", actions("Add task book the movers and then schedule a call with the movers tomorrow at "
                                   "noon and note that the budget is 500"), ["add_task", "add_event", "add_note"])
check("two marks", actions("Mark send report as done and mark budget review as done."), ["set_status", "set_status"])
check("assign it", actions("So, add a task to follow up with the bank tomorrow and assign it to Sam."),
      ["add_task", "assign"])

# ---- a whole session against one data set
data = {}
say = lambda text: V.handle(data, text, TODAY)
log = [
    say("Create a project called Northwind."),
    say("Add task send the draft report to Northwind, due Friday, high priority."),
    say("Add a task to book the site visit, assign to Sam, in the Northwind project."),
    say("Add task collect the electricity bills."),
    say("Move the site visit to in progress."),
    say("Mark the draft report as done."),
    say("Set the due date of the site visit to next Monday and make it high priority."),
    say("Assign collect the bills to Ada."),
    say("Add meeting with the client tomorrow at 10 a.m. Then note that the client wants weekly updates."),
    say("Delete the task electricity bills."),
    say("Mark the moon landing as done."),
]
check("session log", log, [
    'Created project "Northwind"',
    'Added "Send the draft report" to Northwind, due Fri 18 Dec, high priority',
    'Added "Book the site visit" to Northwind, for Sam',
    'Added "Collect the electricity bills" to Northwind',
    'Moved "Book the site visit" to In progress',
    'Marked "Send the draft report" as done',
    '"Book the site visit" is now due Mon 21 Dec\nSet "Book the site visit" to high priority',
    'Assigned "Collect the electricity bills" to Ada',
    'Added "Meeting with the client" to the calendar, tomorrow, Thu 17 Dec at 10:00\n'
    'Saved note "The client wants weekly updates"',
    'Deleted "Collect the electricity bills" from Northwind',
    'Couldn\'t find a task matching "moon landing"',
])
mw = P.find_project(data, "Northwind")
check("session result", [(t["title"], t["status"], t["priority"], t["due"], t["assignee"]) for t in mw["tasks"]],
      [("Send the draft report", "Done", "High", "2026-12-18", ""),
       ("Book the site visit", "In progress", "High", "2026-12-21", "Sam")])
check("session calendar and notes", (len(data["events"]), len(data["notes_list"]), len(data["projects"])), (1, 1, 2))
check("help phrases all parse", [h for h in V.HELP if V.parse(h, TODAY) is None], [])
help_data = {}
check("help phrases all apply without error",
      all(isinstance(V.handle(help_data, h, TODAY), str) for h in V.HELP), True)


@pytest.mark.parametrize("label, got, want", CHECKS, ids=[f"{i:03d} {c[0]}"[:70] for i, c in enumerate(CHECKS)])
def test_check(label, got, want):
    assert got == want, label
