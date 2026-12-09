"""Accounts keep their data apart, against Postgres as the rental_agent role.

Each connection picks its account with set_config('app.account_id'), as the app will.
"""

import os
from contextlib import contextmanager

import psycopg
import pytest

from rental_agent import db

DB = os.environ.get("TEST_DATABASE_URL")
ADMIN = os.environ.get("TEST_ADMIN_DATABASE_URL")
pytestmark = pytest.mark.skipif(not (DB and ADMIN), reason="no test database configured")

# Tables shared by every account, or that say who belongs to which account.
NOT_PER_ACCOUNT = {"expense_categories", "accounts", "users", "memberships"}


def admin(sql, params=()):
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        cur = conn.execute(sql, params)
        return cur.fetchall() if cur.description else None


def account_tables() -> list[str]:
    return [r[0] for r in admin("select tablename from pg_tables where schemaname = 'public' "
                                "order by 1") if r[0] not in NOT_PER_ACCOUNT]


@contextmanager
def as_account(account_id):
    with psycopg.connect(DB, autocommit=True) as conn:
        conn.execute("select set_config('app.account_id', %s, false)", (str(account_id),))
        yield conn


def seed(conn, key: str) -> dict[str, int]:
    """One row in every per-account table. Names and addresses are the same in every account;
    only the Gmail ids and document paths differ, as they are still unique database-wide."""
    def new(sql, *params):
        return conn.execute(sql + " returning id", params).fetchone()[0]

    llc = new("insert into llcs (name) values ('Acme LLC')")
    prop = new("insert into properties (address, city, llc_id) values ('1 Main St', 'Plano', %s)",
               llc)
    tenant = new("insert into tenants (full_name) values ('Jane Doe')")
    lease = new("insert into leases (property_id, start_date, end_date, monthly_rent) "
                "values (%s, '2026-01-01', '2026-12-31', 2000)", prop)
    gmail = new("insert into gmail_connections (google_email, token_enc) "
                "values ('owner@example.com', 'token')")
    job = new("insert into job_runs (job) values ('sync-email')")
    chat = new("insert into chats (title, model) values ('Hello', 'm')")
    def add(sql, *params):
        conn.execute(sql, params)

    add("insert into lease_tenants (lease_id, tenant_id) values (%s, %s)", lease, tenant)
    add("insert into move_outs (lease_id, move_out_date, deposit) "
        "values (%s, '2026-12-31', 2000)", lease)
    add("insert into deposit_deductions (lease_id, description, amount) "
        "values (%s, 'Paint', 100)", lease)
    add("insert into rent_payments (lease_id, amount, paid_on, source_message_id) "
        "values (%s, 2000, '2026-02-01', %s)", lease, f"rent-{key}")
    add("insert into expenses (property_id, amount, spent_on, schedule_e_category, "
        "source_message_id) values (%s, 50, '2026-03-01', 'repairs', %s)", prop, f"expense-{key}")
    add("insert into mortgage_payments (property_id, amount, paid_on, source_message_id) "
        "values (%s, 1500, '2026-02-01', %s)", prop, f"mortgage-{key}")
    add("insert into rent_research (property_id, year, comps) values (%s, 2027, '[]')", prop)
    add("insert into tax_protests (property_id, year) values (%s, 2027)", prop)
    add("insert into reminders (title, property_id, due_on) values ('HOA', %s, '2027-01-01')",
        prop)
    add("insert into email_ingest_log (message_id, outcome, gmail_connection_id) "
        "values (%s, 'rent', %s)", f"msg-{key}", gmail)
    add("insert into sync_runs (gmail_connection_id) values (%s)", gmail)
    add("insert into claude_usage (source, model, cost_usd, job_run_id) "
        "values ('chat', 'm', 0.1, %s)", job)
    add("insert into chat_messages (chat_id, role, content) values (%s, 'user', 'hi')", chat)
    add("insert into reference_documents (path, category, title, content) "
        "values (%s, 'lease', 'Lease', 'text')", f"imports/{key}.pdf")
    return {"property": prop, "lease": lease}


@pytest.fixture
def accounts():
    """Two accounts, A and B, each with one row in every per-account table."""
    def clear():
        admin(f"truncate {', '.join(account_tables())} restart identity cascade")
    clear()
    a, b = (admin("insert into accounts (name) values (%s) returning id", (n,))[0][0]
            for n in ("A", "B"))
    ids = {}
    for account in (a, b):
        with as_account(account) as conn:
            ids[account] = seed(conn, str(account))
    yield a, b, ids
    clear()
    admin("delete from accounts where id in (%s, %s)", (a, b))


def test_each_account_sees_only_its_own_rows(accounts):
    a, b, ids = accounts
    tables = account_tables()
    for account, other in ((a, b), (b, a)):
        with as_account(account) as conn:
            for table in tables:
                mine, others = conn.execute(
                    f"select count(*) filter (where account_id = %s), "
                    f"count(*) filter (where account_id <> %s) from {table}",
                    (account, account)).fetchone()
                assert (mine > 0, others) == (True, 0), table
            # Writing into the other account is refused or changes nothing.
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("insert into tenants (account_id, full_name) values (%s, 'X')",
                             (other,))
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("update tenants set account_id = %s", (other,))
            assert conn.execute("update properties set city = 'X' where id = %s",
                                (ids[other]["property"],)).rowcount == 0
    assert admin("select distinct city from properties") == [("Plano",)]


def test_the_apps_connection_is_one_account(accounts):
    _, b, ids = accounts
    with db.connect(DB, b) as conn:
        assert [p.id for p in db.load_properties(conn)] == [ids[b]["property"]]
        conn.rollback()    # the account stays set after a rollback
        new = conn.execute("insert into tenants (full_name) values ('New') returning account_id")
        assert new.fetchone()[0] == b


def test_a_session_without_an_account_sees_and_adds_nothing(accounts):
    with as_account("") as conn:
        for table in account_tables():
            assert conn.execute(f"select count(*) from {table}").fetchone()[0] == 0, table
        with pytest.raises(psycopg.errors.InvalidTextRepresentation):
            conn.execute("insert into tenants (full_name) values ('X')")


def test_every_data_table_is_scoped_to_an_account():
    """Catches a table added later without an account_id or without the account's policy."""
    columns = dict(admin("""select table_name, column_default from information_schema.columns
                            where table_schema = 'public' and column_name = 'account_id'
                              and is_nullable = 'NO'"""))
    secured = {r[0] for r in admin("""select relname from pg_class
                                      where relnamespace = 'public'::regnamespace
                                        and relkind = 'r' and relrowsecurity""")}
    policies: dict[str, list] = {}
    for table, name, roles, cmd, using, check in admin(
            "select tablename, policyname, roles::text[], cmd, qual, with_check "
            "from pg_policies where schemaname = 'public'"):
        policies.setdefault(table, []).append((name, roles, cmd, using, check))

    rule = "(account_id = (NULLIF(current_setting('app.account_id'::text, true), ''::text))::bigint)"
    for table in account_tables():
        assert "current_setting('app.account_id'" in (columns.get(table) or ""), table
        assert table in secured, table
        assert policies.get(table) == [
            ("rental_agent_account", ["rental_agent"], "ALL", rule, rule)], table
    assert all(t in secured for t in NOT_PER_ACCOUNT)


def test_a_lease_cannot_point_at_another_accounts_property(accounts):
    a, b, ids = accounts
    with as_account(a) as conn, pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("insert into leases (property_id, start_date, end_date, monthly_rent) "
                     "values (%s, '2027-01-01', '2027-12-31', 2100)", (ids[b]["property"],))
