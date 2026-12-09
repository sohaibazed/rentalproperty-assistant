"""Memory: an account's standing rules, added to every chat and every agent run.

Plain Markdown kept on the account (accounts.memory), editable on the web Memory page. The chat
can only *propose* additions; a member confirms them.
"""

from datetime import date

import psycopg

from rental_agent import db

STARTER = """# Memory

Rules and instructions for the rental agent. Every chat and every job reads this.
Write one rule per bullet. Keep anything you wouldn't want sent to Claude out of here.

## Rules

- Ask before assuming which property an expense belongs to.
"""

MAX_CHARS = 20_000   # keep prompts bounded; the Memory page warns when it's longer


def read(conn: psycopg.Connection) -> str:
    text = db.account_memory(conn)
    return STARTER if text is None else text


def write(conn: psycopg.Connection, text: str) -> None:
    db.set_account_memory(conn, text.replace("\r\n", "\n"))


def append_rule(conn: psycopg.Connection, rule: str) -> None:
    rule = " ".join(rule.split())
    if not rule:
        raise ValueError("Empty rule")
    text = read(conn).rstrip("\n")
    write(conn, f"{text}\n- {rule} _(added {date.today():%b %-d, %Y})_\n")


def prompt_section(db_url: str) -> str:
    """Memory as a block to append to a system prompt (empty if there are no rules)."""
    with db.connect(db_url) as conn:
        text = read(conn).strip()
    if not text:
        return ""
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n[memory truncated; shorten it on the Memory page]"
    return ("\n\n## Owner's standing instructions (memory)\n"
            "Follow these unless they conflict with the rules above or with safety.\n\n" + text + "\n")
