"""Shared test setup."""

import pytest


@pytest.fixture(autouse=True)
def no_real_env_file(tmp_path, monkeypatch):
    """Point every test at an env file of its own.

    Without this, a test run on the owner's Mac would read ~/.config/rental-agent/rental.env:
    the real database URL, Claude key and login.
    """
    monkeypatch.setenv("RENTAL_ENV_FILE", str(tmp_path / "no-real-secrets.env"))
