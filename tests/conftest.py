"""Shared test setup."""

import pytest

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
