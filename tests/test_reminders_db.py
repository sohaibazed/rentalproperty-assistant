"""The Reminders page and its Dashboard items against Postgres as the rental_agent role."""

import os
from datetime import date, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from rental_agent import attention, reminders
from rental_agent.jobs.lease import long_date
from rental_agent.web.app import create_app
from rental_agent.web.chat_views import ChatManager
from rental_agent.web.jobs import JobManager
from rental_agent.web.secrets import SecretStore

DB = os.environ.get("TEST_DATABASE_URL")
ADMIN = os.environ.get("TEST_ADMIN_DATABASE_URL")
pytestmark = pytest.mark.skipif(not (DB and ADMIN), reason="no test database configured")
ORIGIN = {"origin": "http://testserver"}


def admin(*statements):
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        for sql in statements:
            conn.execute(sql)


@pytest.fixture
def one_property():
    admin("truncate chat_messages, chats, job_runs, rent_payments, expenses, lease_tenants, "
          "leases, tenants, rent_research, tax_protests, mortgage_payments, reminders, "
          "properties restart identity cascade",
          "insert into properties (address, city, zip) values ('12 Oak St', 'Plano', '75024')")


def items(today: date) -> list[tuple[str, str]]:
    with psycopg.connect(DB) as conn:
        return [(i.level, i.text) for i in attention.reminder_items(conn, today)]


def test_items_run_from_the_lead_time_until_done(one_property):
    admin("insert into reminders (title, property_id, due_on, repeat_months, lead_days) values "
          "('Insurance renewal', 1, '2027-03-01', 12, 30), "
          "('Franchise report', null, '2027-05-15', 12, 45), "
          "('Roof inspection', 1, '2027-02-10', null, 7)")
    assert items(date(2027, 1, 29)) == []
    assert items(date(2027, 1, 30)) == [
        ("soon", "12 Oak St: Insurance renewal is due on March 1, 2027 (30 days left).")]
    assert items(date(2027, 3, 1)) == [
        ("now", "12 Oak St: Roof inspection was due on February 10, 2027."),
        ("soon", "12 Oak St: Insurance renewal is due on March 1, 2027 (today).")]
    assert ("soon", "LLC: Franchise report is due on May 15, 2027 (44 days left).") \
        in items(date(2027, 4, 1))

    # Done: a repeating reminder moves one period on from its due day, a one-off is closed.
    today = date(2027, 3, 20)
    with psycopg.connect(DB) as conn:
        by_title = {r.title: r for r in reminders.load(conn, today)}
        assert by_title["Insurance renewal"].state == "overdue"
        assert reminders.mark_done(conn, by_title["Insurance renewal"]) == date(2028, 3, 1)
        assert reminders.mark_done(conn, by_title["Roof inspection"]) is None
        conn.commit()
        assert [(r.title, r.due_on) for r in reminders.load(conn, today)] == [
            ("Franchise report", date(2027, 5, 15)), ("Insurance renewal", date(2028, 3, 1))]
    assert items(today) == []

    # The Dashboard list includes them, urgent ones first.
    with psycopg.connect(DB) as conn:
        found = attention.items(conn, date(2027, 6, 1))
    assert ("now", "LLC: Franchise report was due on May 15, 2027.") in [
        (i.level, i.text) for i in found]


@pytest.fixture
def client(one_property, tmp_path, monkeypatch):
    for name, value in {"RENTAL_UI_PASSWORD": "pw", "RENTAL_UI_USERNAME": "owner@example.com",
                        "RENTAL_SCHEDULER": "off", "RENTAL_ARTIFACTS_DIR": str(tmp_path),
                        "RENTAL_DATA_DIR": str(tmp_path / "data"),
                        "RENTAL_MEMORY_FILE": str(tmp_path / "memory.md")}.items():
        monkeypatch.setenv(name, value)
    for name in ("RENTAL_SECRET_KEY", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    store = SecretStore(tmp_path / "rental.env")
    store.set("RENTAL_DB_URL", DB)
    app = create_app(store=store, manager=JobManager(store), chats=ChatManager(store))
    with TestClient(app) as client:
        client.post("/login", data={"email": "owner@example.com", "password": "pw"},
                    headers=ORIGIN)
        yield client


def test_page_adds_changes_finishes_and_removes(client):
    today = date.today()
    soon, past = today + timedelta(days=10), today - timedelta(days=3)

    def page() -> str:
        return " ".join(client.get("/reminders").text.split())

    def post(target, data=None):
        return client.post(target, data=data or {}, headers=ORIGIN, follow_redirects=True)

    html = page()
    assert '<a href="/reminders" aria-current="page">Reminders</a>' in html
    assert "No reminders yet." in html

    added = post("/reminders", {"title": "HOA dues", "property_id": "1", "due_on": str(soon),
                                "repeat": "quarterly", "lead_days": "30", "note": "Portal"})
    assert f"Added &#39;HOA dues&#39;, due on {long_date(soon)}." in added.text
    html = page()
    assert f"<td>12 Oak St</td> <td>{long_date(soon)}</td> <td>quarterly</td>" in html
    assert '<span class="pill running">10 days left</span>' in html and "Portal" in html
    dashboard = " ".join(client.get("/dashboard").text.split())
    assert (f"12 Oak St: HOA dues is due on {long_date(soon)} (10 days left). "
            '<a href="/reminders">Open Reminders</a>') in dashboard

    # Change it: now for the LLC, yearly and already past.
    assert "Saved." in post("/reminders/1", {"title": "Franchise report", "property_id": "",
                                             "due_on": str(past), "repeat": "yearly",
                                             "lead_days": "45"}).text
    html = page()
    assert "<td>Franchise report</td> <td>LLC</td>" in html
    assert '<span class="pill failed">overdue</span>' in html and "Portal" not in html

    refused = post("/reminders/1", {"title": "", "due_on": str(past)})
    assert "Not saved: give the reminder a name." in refused.text
    assert "Not saved: the due date is not a date." in post(
        "/reminders", {"title": "Insurance renewal", "due_on": "soon"}).text

    # Done moves it a year on from the due day; it leaves the Dashboard.
    following = reminders.next_due(past, 12)
    assert f"It is next due on {long_date(following)}." in post("/reminders/1/done").text
    assert f"<td>{long_date(following)}</td>" in page()
    assert "Franchise report" not in client.get("/dashboard").text

    assert "Removed &#39;Franchise report&#39;." in post("/reminders/1/remove").text
    assert "No reminders yet." in page()
    # A closed reminder can't be changed or finished again, and the row is still there.
    assert post("/reminders/1/done").status_code == 404
    assert post("/reminders/1", {"title": "x", "due_on": str(soon)}).status_code == 404
    assert post("/reminders/7/remove").status_code == 404
    with psycopg.connect(DB) as conn:
        assert conn.execute("select count(*) from reminders where closed_at is not null"
                            ).fetchone()[0] == 1


def test_a_database_without_the_new_table_points_to_the_schema(client):
    admin("alter table reminders rename to reminders_away")
    try:
        answer = client.get("/reminders", follow_redirects=True)
    finally:
        admin("alter table reminders_away rename to reminders")
    assert "Run supabase/schema.sql again" in answer.text
