"""Dated obligations the owner adds on the Reminders page: insurance renewal, HOA dues,
property tax, the LLC's Texas franchise filing.

A reminder has the next day it is due and how often it repeats. It reaches the Dashboard's
Needs attention list `lead_days` before that day and stays there until the owner marks it
done. Done moves the day one period ahead; a reminder that does not repeat is closed.

The app does not know any of these dates: the owner enters them. Nothing here pays or files
anything.
"""

import calendar
from dataclasses import dataclass
from datetime import date

import psycopg

from rental_agent import db

# How often a reminder repeats, as the page names it -> months between due days.
REPEATS: dict[str, int | None] = {
    "once": None, "monthly": 1, "quarterly": 3, "twice a year": 6, "yearly": 12,
}
REPEAT_NAMES = {months: name for name, months in REPEATS.items()}
DEFAULT_LEAD_DAYS = 30
# For a reminder that is not about one property (the franchise filing).
LLC_LABEL = "LLC"


@dataclass(frozen=True)
class Reminder:
    id: int
    title: str
    property_id: int | None
    label: str                  # the property's address, or "LLC"
    due_on: date
    repeat_months: int | None   # None: once
    lead_days: int
    note: str | None
    days_left: int              # negative when the day has passed
    state: str                  # "overdue", "due" (inside the lead time) or "later"

    @property
    def repeat(self) -> str:
        return REPEAT_NAMES[self.repeat_months]


def next_due(due_on: date, months: int) -> date:
    """The same day `months` later. A month that is too short gives its last day, so
    January 31 monthly goes to February 28."""
    index = due_on.year * 12 + due_on.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(due_on.day, calendar.monthrange(year, month)[1]))


def state(due_on: date, lead_days: int, today: date) -> str:
    days = (due_on - today).days
    if days < 0:
        return "overdue"
    return "due" if days <= lead_days else "later"


def validate(form: dict, property_ids: set[int]) -> dict:
    """The page's add and edit form as the columns to save. A ValueError's message finishes
    the sentence "Not saved: ..."."""
    title = str(form.get("title") or "").strip()
    if not title:
        raise ValueError("give the reminder a name")
    try:
        due_on = date.fromisoformat(str(form.get("due_on") or ""))
    except ValueError:
        raise ValueError("the due date is not a date") from None
    repeat = str(form.get("repeat") or "once")
    if repeat not in REPEATS:
        raise ValueError(f"'{repeat}' is not one of {', '.join(REPEATS)}")
    try:
        lead_days = int(str(form.get("lead_days") or DEFAULT_LEAD_DAYS))
    except ValueError:
        raise ValueError("the days of warning must be a whole number") from None
    if not 0 <= lead_days <= 365:
        raise ValueError("the days of warning must be from 0 to 365")
    chosen = str(form.get("property_id") or "")
    if chosen and not (chosen.isdigit() and int(chosen) in property_ids):
        raise ValueError("that property is not in the database")
    return {"title": title, "property_id": int(chosen) if chosen else None, "due_on": due_on,
            "repeat_months": REPEATS[repeat], "lead_days": lead_days,
            "note": str(form.get("note") or "").strip() or None}


def load(conn: psycopg.Connection, today: date) -> list[Reminder]:
    """Every open reminder, the next one due first."""
    found = []
    for row in db.reminders_open(conn):
        if row["property_id"] is None:
            label = LLC_LABEL
        else:
            label = db.Property(row["property_id"], row["address"], row["unit"]).label
        found.append(Reminder(
            id=row["id"], title=row["title"], property_id=row["property_id"], label=label,
            due_on=row["due_on"], repeat_months=row["repeat_months"],
            lead_days=row["lead_days"], note=row["note"],
            days_left=(row["due_on"] - today).days,
            state=state(row["due_on"], row["lead_days"], today)))
    return found


def mark_done(conn: psycopg.Connection, reminder: Reminder) -> date | None:
    """Move a repeating reminder one period ahead and return its new day, or close one that
    does not repeat and return None. The period counts from the due day, not from today, so
    paying late does not shift the schedule."""
    if reminder.repeat_months is None:
        db.close_reminder(conn, reminder.id)
        return None
    following = next_due(reminder.due_on, reminder.repeat_months)
    db.set_reminder_due(conn, reminder.id, following)
    return following
