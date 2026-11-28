"""The secrets you enter on the Settings page, kept in the env file.

They are saved, in plain text, in `~/.config/rental-agent/rental.env` on your Mac (see
rental_agent/envfile.py), next to the logins `make init-env` puts there. The file is not in
a Docker volume, so removing volumes or starting from another folder never loses them.
Saved values are never sent back to the browser.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from rental_agent import envfile
from rental_agent.config import env_file_path


@dataclass(frozen=True)
class SecretSpec:
    name: str
    label: str
    help: str
    multiline: bool = False


SECRETS: list[SecretSpec] = [
    SecretSpec("RENTAL_DB_URL", "Supabase database URL",
               "Postgres connection string for the rental_agent role "
               "(Supabase > Project Settings > Database)."),
    SecretSpec("ANTHROPIC_API_KEY", "Anthropic API key",
               "From console.anthropic.com. Set this or the Claude Code token."),
    SecretSpec("CLAUDE_CODE_OAUTH_TOKEN", "Claude Code OAuth token",
               "Run `claude setup-token` on your Mac to get one. Used if no API key is set."),
    SecretSpec("GMAIL_CLIENT_CONFIG", "Gmail OAuth client (JSON)",
               "Google Cloud > APIs & Services > Credentials > OAuth client ID (Web application, "
               "with the redirect URI shown in the Gmail box below) > "
               "Download JSON, then paste it here.", multiline=True),
]
# Written by the "Connect Gmail" flow, not typed in.
GMAIL_TOKEN = "GMAIL_TOKEN"
JSON_SECRETS = ("GMAIL_CLIENT_CONFIG", GMAIL_TOKEN)
ALLOWED = {s.name for s in SECRETS} | {GMAIL_TOKEN}


class SecretStore:
    def __init__(self, path: Path):
        self.path = path

    @classmethod
    def from_env(cls) -> "SecretStore":
        return cls(env_file_path())

    def load(self) -> dict[str, str]:
        """The Settings-page secrets only; the file's logins are not handed to jobs."""
        return {n: v for n, v in envfile.read(self.path).items() if n in ALLOWED and v}

    def set(self, name: str, value: str) -> None:
        if name not in ALLOWED:
            raise ValueError(f"Unknown secret: {name}")
        value = value.strip()
        if name in JSON_SECRETS:
            # Rejects pasted text that isn't JSON, and puts it on one line for the env file.
            value = json.dumps(json.loads(value), separators=(",", ":"))
        envfile.update(self.path, {name: value})

    def delete(self, name: str) -> None:
        if name in ALLOWED:
            envfile.update(self.path, {name: None})

    def status(self) -> dict[str, str]:
        """What the UI may show: never the value, only whether it's set (and a short hint)."""
        values = self.load()
        out = {}
        for name in ALLOWED:
            v = values.get(name)
            if not v:
                out[name] = ""
            elif name in JSON_SECRETS:
                out[name] = "set"
            else:
                out[name] = f"set (ends …{v[-4:]})" if len(v) > 12 else "set"
        return out
