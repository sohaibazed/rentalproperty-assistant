"""Reminder dates and the form check, without a database."""

from datetime import date

import pytest

from rental_agent import reminders


def test_next_due_keeps_the_day_and_stops_at_a_short_month():
    assert reminders.next_due(date(2026, 5, 15), 12) == date(2027, 5, 15)
    assert reminders.next_due(date(2026, 11, 30), 3) == date(2027, 2, 28)    # over the year end
    assert reminders.next_due(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert reminders.next_due(date(2024, 2, 29), 12) == date(2025, 2, 28)
    assert reminders.next_due(date(2026, 6, 30), 6) == date(2026, 12, 30)


def test_state_runs_from_the_lead_time_to_overdue():
    due = date(2027, 3, 1)
    assert reminders.state(due, 30, date(2027, 1, 29)) == "later"            # 31 days ahead
    assert reminders.state(due, 30, date(2027, 1, 30)) == "due"              # 30 days ahead
    assert reminders.state(due, 30, date(2027, 3, 1)) == "due"               # the day itself
    assert reminders.state(due, 30, date(2027, 3, 2)) == "overdue"
    assert reminders.state(due, 0, date(2027, 2, 28)) == "later"


def test_validate_reads_the_form():
    form = {"title": "  HOA dues ", "property_id": "1", "due_on": "2027-01-01",
            "repeat": "quarterly", "lead_days": "14", "note": " "}
    assert reminders.validate(form, {1}) == {
        "title": "HOA dues", "property_id": 1, "due_on": date(2027, 1, 1), "repeat_months": 3,
        "lead_days": 14, "note": None}
    # No property is the LLC; the repeat and the days of warning have defaults.
    saved = reminders.validate({"title": "Franchise report", "due_on": "2027-05-15"}, {1})
    assert (saved["property_id"], saved["repeat_months"], saved["lead_days"]) == (None, None, 30)


@pytest.mark.parametrize("change, message", [
    ({"title": " "}, "give the reminder a name"),
    ({"due_on": "soon"}, "the due date is not a date"),
    ({"repeat": "weekly"}, "'weekly' is not one of"),
    ({"lead_days": "a month"}, "must be a whole number"),
    ({"lead_days": "400"}, "from 0 to 365"),
    ({"property_id": "9"}, "that property is not in the database"),
])
def test_validate_refuses(change, message):
    form = {"title": "HOA dues", "due_on": "2027-01-01", "repeat": "yearly", "lead_days": "30"}
    with pytest.raises(ValueError, match=message):
        reminders.validate(form | change, {1})
