"""End-to-end sync against a real Postgres, as the restricted rental_agent role.

Needs TEST_DATABASE_URL (a rental_agent login on a database with supabase/schema.sql applied)
and TEST_ADMIN_DATABASE_URL (to seed properties/leases, which the app never inserts).
"""

import asyncio
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest

from rental_agent import db, email_review, gmail
from rental_agent.config import Settings
from rental_agent.jobs import email_sync

DB = os.environ.get("TEST_DATABASE_URL")
ADMIN = os.environ.get("TEST_ADMIN_DATABASE_URL")
pytestmark = pytest.mark.skipif(not (DB and ADMIN), reason="no test database configured")

MESSAGES = {
    "rent1": gmail.EmailMessage("rent1", "bank@x.com", "Deposit", datetime(2026, 11, 2, tzinfo=UTC),
                                "Received $1800 from Jane for 12 Oak St"),
    "exp1": gmail.EmailMessage("exp1", "hd@y.com", "Receipt", datetime(2026, 11, 3, tzinfo=UTC),
                               "Total $54.20", [gmail.Attachment("a1", "receipt.pdf", "application/pdf")]),
    "mort1": gmail.EmailMessage("mort1", "me@x.com", "Fwd: We received your Citizens home loan payment.",
                                datetime(2026, 11, 2, tzinfo=UTC),
                                "Property Address: 12 Oak St. Payment Date: November 1, 2026 Amount: $2,757.12"),
    "spam": gmail.EmailMessage("spam", "promo@z.com", "Sale", datetime(2026, 11, 4, tzinfo=UTC), "50% off"),
}

EXTRACTIONS = {
    "rent1": {"kind": "rent", "amount": 1800, "date": "2026-11-02", "counterparty": "Jane",
              "description": None, "category": None, "property_id": None, "confidence": 0.95,
              "reason": "deposit"},
    "exp1": {"kind": "expense", "amount": 54.2, "date": "2026-11-03", "counterparty": "Home Depot",
             "description": "parts", "category": "repairs", "property_id": None, "confidence": 0.9,
             "reason": "receipt"},
    "mort1": {"kind": "mortgage", "amount": 2757.12, "date": "2026-11-01", "counterparty": "Citizens",
              "description": None, "category": None, "property_id": None, "confidence": 0.95,
              "reason": "payment received"},
    "spam": {"kind": "ignore", "amount": None, "date": None, "counterparty": None,
             "description": None, "category": None, "property_id": None, "confidence": 0.99,
             "reason": "marketing"},
}


@pytest.fixture
def seeded():
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        conn.execute("truncate rent_payments, expenses, email_ingest_log, sync_runs, lease_tenants, leases, "
                     "tenants, properties restart identity cascade")
        pid = conn.execute("insert into properties (address) values ('12 Oak St') returning id").fetchone()[0]
        tid = conn.execute("insert into tenants (full_name) values ('Jane') returning id").fetchone()[0]
        lid = conn.execute("insert into leases (property_id, start_date, end_date, monthly_rent) "
                           "values (%s, '2026-01-01', '2026-12-31', 1800) returning id", (pid,)).fetchone()[0]
        conn.execute("insert into lease_tenants values (%s, %s)", (lid, tid))
    for kind in EXTRACTIONS.values():
        if kind["kind"] in ("rent", "mortgage"):
            kind["property_id"] = pid
    yield pid
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        conn.execute("delete from email_ingest_log where outcome = 'pending'")


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    monkeypatch.setattr(gmail, "get_service", lambda _p: object())
    monkeypatch.setattr(gmail, "search_message_ids", lambda _s, _q: list(MESSAGES))
    monkeypatch.setattr(gmail, "get_message", lambda _s, mid: MESSAGES[mid])
    monkeypatch.setattr(gmail, "get_attachment_bytes", lambda _s, _m, _a: b"%PDF-fake")

    async def fake_extract(msg, _props, _categories, _model, _env, _db_url):
        return dict(EXTRACTIONS[msg.message_id])

    monkeypatch.setattr(email_sync, "extract", fake_extract)
    sources = tmp_path / "sources.toml"
    sources.write_text('[rent]\nsenders=["bank@x.com"]\n')
    return Settings(model="test", db_url=DB, artifacts_dir=tmp_path / "artifacts",
                    reference_dir=tmp_path, email_sources_path=sources,
                    gmail_token="{}")


def test_sync_stages_then_approval_records_and_dedupes(seeded, fakes):
    first = asyncio.run(email_sync.run(fakes, since=date(2026, 11, 1), dry_run=False))
    assert (first.rent, first.expenses, first.mortgage, first.ignored, first.errors) \
        == (1, 1, 1, 1, [])

    assert len(first.review) == 3
    with db.connect(DB) as conn:
        assert db.year_totals(conn, 2026)["rent"] == 0
        assert db.year_totals(conn, 2026)["expenses"] == 0
        assert db.mortgage_payment_dates(conn) == []
        assert db.review_count(conn) == 3
        assert conn.execute("select status, inserted from sync_runs").fetchone() == ("success", 0)
        proposals = {row["message_id"]: row["proposal"] for row in db.pending_emails(conn)}
        assert set(proposals) == {"rent1", "exp1", "mort1"}
        assert (fakes.artifacts_dir / proposals["exp1"]["receipt_path"]).read_bytes() == b"%PDF-fake"
        for mid, prop in proposals.items():
            form = {**prop, "payer": prop["counterparty"], "vendor": prop["counterparty"],
                    "lender": prop["counterparty"]}
            email_review.resolve(conn, mid, "approve", form, "owner@example.com", date.today())
        assert db.pending_emails(conn) == []
        assert db.year_totals(conn, 2026)["rent"] == Decimal(1800)
        assert db.year_totals(conn, 2026)["expenses"] == Decimal("54.20")
        assert db.mortgage_payment_dates(conn) == [(seeded, date(2026, 11, 1))]
        with pytest.raises(email_review.MissingProposal):
            email_review.resolve(conn, "rent1", "approve", {}, "owner@example.com", date.today())
        assert conn.execute("select outcome, reviewed_by from email_ingest_log "
                            "where message_id = 'mort1'").fetchone() == ("mortgage", "owner@example.com")
        conn.commit()

    second = asyncio.run(email_sync.run(fakes, since=None, dry_run=False))
    assert second.already_processed == 4
    assert second.rent + second.expenses + second.mortgage + second.ignored == 0
    assert second.since == date.today() - timedelta(days=2)  # last success minus overlap
    assert (fakes.artifacts_dir / str(date.today().year)).glob("sync-*.md")


def test_dry_run_writes_nothing(seeded, fakes):
    report = asyncio.run(email_sync.run(fakes, since=date(2026, 11, 1), dry_run=True))
    assert report.rent == 1
    with psycopg.connect(ADMIN) as conn:
        assert conn.execute("select count(*) from email_ingest_log").fetchone()[0] == 0
        assert conn.execute("select count(*) from sync_runs").fetchone()[0] == 0


def test_rejection_survives_repeat_sync(seeded, fakes):
    asyncio.run(email_sync.run(fakes, since=date(2026, 11, 1), dry_run=False))
    with db.connect(DB) as conn:
        email_review.resolve(conn, "exp1", "reject", {}, "owner@example.com", date.today())
        conn.commit()
    again = asyncio.run(email_sync.run(fakes, since=date(2026, 11, 1), dry_run=False))
    assert again.already_processed == 4
    with db.connect(DB) as conn:
        assert db.year_totals(conn, 2026)["expenses"] == 0
        assert {row["message_id"] for row in db.pending_emails(conn)} == {"rent1", "mort1"}


def test_role_cannot_delete(seeded):
    with psycopg.connect(DB) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("delete from expenses")
