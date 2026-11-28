"""The env file: every secret and login the app needs, in one plain-text file on the Mac.

The file is `~/.config/rental-agent/rental.env` (RENTAL_ENV_FILE). It is outside the repo, so
it can't be committed, and it is the same file whether the app starts from the main checkout
or a worktree. `make up` gives it to Docker Compose, and the app container mounts its folder,
so the Settings page and "Connect Gmail" save into the same file.

The file is NOT encrypted. Anyone who can read it has the database, the Claude key and the
web UI password. It is created readable by the owner only (mode 600).

Format, one value per line, which Docker Compose reads the same way:

    NAME='value'

Single quotes keep every character as it is ($, #, " and spaces included). A value can't
hold a single quote or a line break; JSON values are stored on one line.
"""

import os
import re
from pathlib import Path

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def read(path: Path) -> dict[str, str]:
    """The values in the file; an empty dict when there is no file."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if parsed := _parse(line):
            values[parsed[0]] = parsed[1]
    return values


def update(path: Path, changes: dict[str, str | None]) -> None:
    """Set the given values (None removes one). Other lines, and comments, stay as they are."""
    lines = path.read_text().splitlines() if path.is_file() else []
    left = dict(changes)
    out: list[str] = []
    for line in lines:
        parsed = _parse(line)
        if parsed is None or parsed[0] not in changes:
            out.append(line)
            continue
        value = left.pop(parsed[0], None)             # a name listed twice is written once
        if value is not None:
            out.append(_format(parsed[0], value))
    out += [_format(name, value) for name, value in left.items() if value is not None]

    path.parent.mkdir(parents=True, exist_ok=True)
    # Written under another name and renamed: a crash never leaves half a file. Created with
    # mode 600 from the start, so the secrets are never readable by others, even briefly.
    partial = path.with_name(path.name + ".partial")
    with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write("\n".join(out) + "\n")
    partial.chmod(0o600)
    partial.replace(path)


def _parse(line: str) -> tuple[str, str] | None:
    """(name, value) for a `NAME=value` line; None for a blank line or a comment."""
    match = _LINE.match(line)
    if not match or line.lstrip().startswith("#"):
        return None
    name, raw = match.group(1), match.group(2).strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return name, raw[1:-1]
    return name, raw.split(" #", 1)[0].strip()         # unquoted: a trailing comment is dropped


def _format(name: str, value: str) -> str:
    if "'" in value or "\n" in value or "\r" in value:
        raise ValueError(f"{name} can't contain a single quote or a line break")
    return f"{name}='{value}'"
