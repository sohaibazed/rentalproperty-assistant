"""The Phoenix account step, against a small stand-in for Phoenix (no network)."""

import pytest

from rental_agent import phoenix_login

EMAIL = "owner@example.com"
KEY = "the-app-key"


class FakePhoenix:
    """Accounts as Phoenix keeps them: a password, and whether it must be changed."""

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}

    def client(self, base_url: str, api_key: str | None = None) -> "FakeClient":
        return FakeClient(self, api_key)


class FakeClient:
    def __init__(self, server: FakePhoenix, api_key: str | None) -> None:
        self.server, self.api_key, self.email = server, api_key, None

    def call(self, path: str, body: dict | None = None):
        users = self.server.users
        if path == "/healthz":
            return 200, None
        if path == "/v1/users" and body is None:
            assert self.api_key == KEY
            return 200, {"data": [{"id": f"id-{e}", "email": e} for e in users]}
        if path == "/v1/users":
            assert self.api_key == KEY
            user = body["user"]
            users[user["email"]] = {"password": user["password"], "must_change": True}
            return 201, {}
        raise AssertionError(path)

    def sign_in(self, email: str, password: str) -> bool:
        ok = email in self.server.users and self.server.users[email]["password"] == password
        self.email = email if ok else None
        return ok

    def graphql(self, query: str, variables: dict, what: str) -> None:
        change = variables["input"]
        if "patchUser" in query:                       # the admin resets an account
            assert self.api_key == KEY
            email = change["userId"].removeprefix("id-")
            self.server.users[email] = {"password": change["newPassword"], "must_change": True}
        else:                                          # the account changes its own password
            user = self.server.users[self.email]
            assert change["currentPassword"] == user["password"]
            user.update(password=change["newPassword"], must_change=False)


@pytest.fixture
def phoenix(monkeypatch) -> FakePhoenix:
    server = FakePhoenix()
    monkeypatch.setattr(phoenix_login, "_Client", server.client)
    return server


def test_first_run_creates_the_account_with_nothing_left_to_change(phoenix):
    assert phoenix_login.ensure("http://phoenix", KEY, EMAIL, "web-password") == "created"
    assert phoenix.users[EMAIL] == {"password": "web-password", "must_change": False}


def test_a_second_run_changes_nothing(phoenix):
    phoenix_login.ensure("http://phoenix", KEY, EMAIL, "web-password")
    assert phoenix_login.ensure("http://phoenix", KEY, EMAIL, "web-password") == "already set"


def test_a_changed_web_password_reaches_phoenix(phoenix):
    phoenix_login.ensure("http://phoenix", KEY, EMAIL, "web-password")
    assert phoenix_login.ensure("http://phoenix", KEY, EMAIL, "new-password") == "password updated"
    assert phoenix.users[EMAIL] == {"password": "new-password", "must_change": False}
