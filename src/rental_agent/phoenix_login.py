"""Give Phoenix (the trace viewer) the same login as the web UI.

Phoenix keeps its own accounts. Its built-in admin is always `admin@localhost`, and an account
made by an admin must change its password at the first sign-in. To end with an account that
has the web UI's email and password and nothing left to change, `ensure()`:

1. signs in with the email and password; if that works, there is nothing to do;
2. as the admin (the app's key), creates the account, or resets it, with a one-time password;
3. signs in as the account and changes the one-time password to the web UI password, which
   is the step Phoenix asks a person to do.

`make up` runs this after every start, so a changed web UI password reaches Phoenix too.
The passwords travel only inside the Docker network, in request bodies, never in a URL.
"""

import json
import secrets
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from typing import Any

WAIT_SECONDS = 90                  # Phoenix needs a few seconds to start
TIMEOUT = 15

CHANGE_OWN_PASSWORD = """
mutation ($input: PatchViewerInput!) { patchViewer(input: $input) { user { id } } }
"""
RESET_PASSWORD = """
mutation ($input: PatchUserInput!) { patchUser(input: $input) { user { id } } }
"""


class PhoenixError(RuntimeError):
    pass


class _Client:
    """JSON calls to Phoenix, either with the admin key or with a signed-in session's cookies."""

    def __init__(self, base_url: str, api_key: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        """POST `body` (or GET without one). Returns the status and the decoded JSON, if any."""
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers)
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None

    def sign_in(self, email: str, password: str) -> bool:
        status, _ = self.call("/auth/login", {"email": email, "password": password})
        return status == 204

    def graphql(self, query: str, variables: dict[str, Any], what: str) -> None:
        status, reply = self.call("/graphql", {"query": query, "variables": variables})
        if status != 200 or not reply or reply.get("errors"):
            # Only Phoenix's own message: the variables hold passwords and are never printed.
            detail = (reply or {}).get("errors", [{}])[0].get("message", f"HTTP {status}")
            raise PhoenixError(f"Phoenix could not {what}: {detail}")


def ensure(base_url: str, api_key: str, email: str, password: str) -> str:
    """Make `email` / `password` a working Phoenix admin login. Returns what was done."""
    _wait_until_up(base_url)
    if _Client(base_url).sign_in(email, password):
        return "already set"

    admin = _Client(base_url, api_key)
    one_time = secrets.token_urlsafe(24)
    user_id = _find_user(admin, email)
    if user_id is None:
        status, reply = admin.call("/v1/users", {
            "user": {"email": email, "username": email, "role": "ADMIN",
                     "auth_method": "LOCAL", "password": one_time},
            "send_welcome_email": False})
        if status != 201:
            raise PhoenixError(f"Phoenix could not create the account: {_detail(status, reply)}")
        done = "created"
    else:
        admin.graphql(RESET_PASSWORD, {"input": {"userId": user_id, "newPassword": one_time}},
                      "reset the account's password")
        done = "password updated"

    owner = _Client(base_url)
    if not owner.sign_in(email, one_time):
        raise PhoenixError("Phoenix refused the one-time password for the new account.")
    owner.graphql(CHANGE_OWN_PASSWORD,
                  {"input": {"newPassword": password, "currentPassword": one_time}},
                  "set the account's password")
    if not _Client(base_url).sign_in(email, password):
        raise PhoenixError("Phoenix did not accept the login after setting it.")
    return done


def _wait_until_up(base_url: str) -> None:
    client = _Client(base_url)
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        try:
            if client.call("/healthz")[0] == 200:
                return
        except OSError:                                # not listening yet
            pass
        if time.monotonic() > deadline:
            raise PhoenixError(f"Phoenix did not answer at {base_url} within {WAIT_SECONDS}s.")
        time.sleep(2)


def _find_user(admin: _Client, email: str) -> str | None:
    """The account's Phoenix ID, or None. Follows the pages of the user list."""
    cursor = None
    while True:
        status, reply = admin.call("/v1/users" + (f"?cursor={cursor}" if cursor else ""))
        if status != 200 or reply is None:
            raise PhoenixError(f"Phoenix could not list accounts: {_detail(status, reply)}")
        for user in reply["data"]:
            if user.get("email", "").lower() == email.lower():
                return user["id"]
        cursor = reply.get("next_cursor")
        if not cursor:
            return None


def _detail(status: int, reply: Any) -> str:
    return f"HTTP {status} {reply.get('detail', '') if isinstance(reply, dict) else ''}".strip()
