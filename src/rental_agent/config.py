"""Runtime configuration.

Secrets and logins come from environment variables, or else from the env file on the Mac
(`~/.config/rental-agent/rental.env`; see rental_agent/envfile.py).
"""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from rental_agent import db, envfile

# Secret names shared by the environment and the web app's secrets store.
CLAUDE_SECRET_NAMES = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")

# The account the env file's Gmail connection (GMAIL_TOKEN) belongs to: the one the original
# owner's data moved into. Until each account connects its own mailbox, no other account syncs.
GMAIL_ACCOUNT = 1

# Model id -> the name shown in the chat's model menu.
MODELS = {
    "claude-opus-5-5": "Opus 5.5",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-haiku-5-5": "Haiku 5.5",
}


def env_file_path() -> Path:
    return _path("RENTAL_ENV_FILE", "~/.config/rental-agent/rental.env")


def setting(name: str) -> str | None:
    """Read NAME from the environment, or else from the env file."""
    return os.environ.get(name) or envfile.read(env_file_path()).get(name) or None


def _path(name: str, default: str) -> Path:
    return Path(os.environ.get(name, default)).expanduser().resolve()


def account_folder(account_id: int) -> str:
    """Each account's files are in a folder of its own under artifacts/, reference/ and data/.
    Not just the number: artifacts/ also holds year folders such as 2026."""
    return f"account-{account_id}"


def _account_path(name: str, default: str) -> Path:
    try:
        account_id = db.current_account.get()
    except LookupError:
        raise RuntimeError("No account chosen for this folder") from None
    return _path(name, default) / account_folder(account_id)


def data_dir() -> Path:
    """Local app state: the chat's SDK session files. Safe to lose. In Docker this is
    ~/.config/rental-agent/data on the Mac, not a Docker volume."""
    return _account_path("RENTAL_DATA_DIR", "./data")


def artifacts_root() -> Path:
    """artifacts/ itself, with every account's folder in it."""
    return _path("RENTAL_ARTIFACTS_DIR", "./artifacts")


def artifacts_dir() -> Path:
    return _account_path("RENTAL_ARTIFACTS_DIR", "./artifacts")


def reference_root() -> Path:
    return _path("RENTAL_REFERENCE_DIR", "./reference")


def reference_dir() -> Path:
    return _account_path("RENTAL_REFERENCE_DIR", "./reference")


def gmail_client_secrets_path() -> Path:
    return _path("GMAIL_CLIENT_SECRETS", "~/.config/rental-agent/gmail_client.json")


def gmail_token_path() -> Path:
    return _path("GMAIL_TOKEN_PATH", "~/.config/rental-agent/gmail.token.json")


@dataclass(frozen=True)
class DefaultModels:
    jobs: str      # every job that calls Claude
    chat: str      # what a new chat starts on


def load_default_models() -> DefaultModels:
    """Read config/models.toml (RENTAL_MODELS_FILE). Read on every call, so an edit applies to
    the next job or chat without a restart."""
    path = _path("RENTAL_MODELS_FILE", "./config/models.toml")
    try:
        data = tomllib.loads(path.read_text())
    except FileNotFoundError:
        raise RuntimeError(f"Default models file not found: {path}") from None
    for key in ("jobs", "chat"):
        if data.get(key) not in MODELS:
            raise ValueError(f"{path.name}: {key} must be one of {', '.join(MODELS)}")
    return DefaultModels(jobs=data["jobs"], chat=data["chat"])


@dataclass(frozen=True)
class Settings:
    model: str                                                 # the jobs' model
    db_url: str
    artifacts_dir: Path
    reference_dir: Path
    email_sources_path: Path
    claude_env: dict[str, str] = field(default_factory=dict)   # passed to the Claude process
    gmail_token: str | None = None                             # authorized-user JSON


def database_url(secrets: Mapping[str, str] | None = None) -> str:
    # The environment wins, so a command run with its own RENTAL_DB_URL (a test database,
    # say) never reaches the database named in the env file.
    db_url = os.environ.get("RENTAL_DB_URL") or (secrets or {}).get("RENTAL_DB_URL")
    if not db_url:
        raise RuntimeError("RENTAL_DB_URL is not set (environment variable or web Settings page)")
    return db_url


def load_settings(secrets: Mapping[str, str] | None = None) -> Settings:
    """The settings for the current account (db.current_account)."""
    secrets = secrets or {}

    def value(name: str) -> str | None:
        return os.environ.get(name) or secrets.get(name) or None

    db_url = database_url(secrets)
    gmail_token = None
    if db.current_account.get(None) == GMAIL_ACCOUNT:
        gmail_token = secrets.get("GMAIL_TOKEN")
        if gmail_token is None and gmail_token_path().exists():
            gmail_token = gmail_token_path().read_text()

    return Settings(
        model=load_default_models().jobs,
        db_url=db_url,
        artifacts_dir=artifacts_dir(),
        reference_dir=reference_dir(),
        email_sources_path=_path("RENTAL_EMAIL_SOURCES", "./config/email_sources.toml"),
        claude_env={n: v for n in CLAUDE_SECRET_NAMES if (v := value(n))},
        gmail_token=gmail_token,
    )


@dataclass(frozen=True)
class EmailRule:
    """A narrow match: from one of `senders` AND with every phrase in the subject."""
    senders: list[str]
    subject_all: list[str]


@dataclass(frozen=True)
class EmailSources:
    rent_senders: list[str]
    expense_senders: list[str]
    expense_subject_keywords: list[str]
    rules: list[EmailRule] = field(default_factory=list)


def load_email_sources(path: Path) -> EmailSources:
    data = tomllib.loads(path.read_text())
    # Every other section, such as [hoa], is a narrow rule.
    rules = []
    for name, section in data.items():
        if name in ("rent", "expenses"):
            continue
        rule = EmailRule(section.get("senders", []), section.get("subject_all", []))
        if not rule.senders or not rule.subject_all:
            raise ValueError(f"email_sources.toml [{name}] needs both senders and subject_all")
        rules.append(rule)
    return EmailSources(
        rent_senders=data.get("rent", {}).get("senders", []),
        expense_senders=data.get("expenses", {}).get("senders", []),
        expense_subject_keywords=data.get("expenses", {}).get("subject_keywords", []),
        rules=rules,
    )
