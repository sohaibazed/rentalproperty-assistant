"""Shared test setup."""

import os

import psycopg
import pytest

from rental_agent import db
from rental_agent.web import auth
from tests import access


@pytest.fixture(autouse=True)
def no_real_env_file(tmp_path, monkeypatch):
    """Point every test at an env file of its own.

    Without this, a test run on the owner's Mac would read ~/.config/rental-agent/rental.env:
    the real database URL, Claude key and Cloudflare settings.
    """
    monkeypatch.setenv("RENTAL_ENV_FILE", str(tmp_path / "no-real-secrets.env"))


@pytest.fixture(autouse=True)
def cloudflare_access(monkeypatch):
    """The app checks Cloudflare Access JWTs against tests/access.py's key, not Cloudflare's."""
    monkeypatch.setenv("CF_ACCESS_TEAM_DOMAIN", access.TEAM)
    monkeypatch.setenv("CF_ACCESS_AUD", access.AUD)
    monkeypatch.setattr(auth, "PyJWKClient", access.FakeKeys)


@pytest.fixture(autouse=True)
def current_account():
    """Tests work in account 1, as the web app does for a request or a job for its run."""
    token = db.current_account.set(1)
    yield
    db.current_account.reset(token)


@pytest.fixture(autouse=True, scope="session")
def test_database_account():
    """Give the test database an account 1, owned by access.OWNER (also the platform admin),
    and make it the default account of the tests' own SQL connections.

    Rows belong to the account in the session setting app.account_id (supabase/schema.sql);
    db.connect sets it, and seeding SQL in the tests gets this default. Does nothing without
    a test database.
    """
    admin = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not admin:
        return
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute("""do $$ begin
                          execute format('alter database %I set app.account_id = 1',
                                         current_database());
                        end $$""")
        access.seed_owner(conn)
