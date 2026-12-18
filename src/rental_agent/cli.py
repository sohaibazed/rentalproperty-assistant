"""Command-line entry point. Job commands come from rental_agent.runner.JOBS."""

import argparse
import asyncio
import json
import logging
import os
import secrets
import sys
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg

from rental_agent import (
    backup,
    categories,
    db,
    demo,
    doc_import,
    envfile,
    gmail,
    local_text,
    memory,
    pii,
    runner,
)
from rental_agent.config import (
    account_folder,
    artifacts_dir,
    artifacts_root,
    database_url,
    env_file_path,
    gmail_client_secrets_path,
    gmail_token_path,
    load_settings,
    reference_root,
)
from rental_agent.web.secrets import SecretStore

# Random values `init-env` creates; nobody types them.
GENERATED = {
    "RENTAL_SECRET_KEY": "signs the web UI's session cookie (messages, Gmail sign-in)",
}
ENV_FILE_HEADER = """\
# Rental Agent: every secret, in plain text. Keep this file private.
# Format: NAME='value' in single quotes. A value can't hold a single quote.
# After editing by hand, run `make up` again.
#
# Required: the Cloudflare Tunnel and Access settings (SETUP.md, section 2). Fill in the four
# lines below and remove the "# " in front of each.
# CLOUDFLARE_TUNNEL_TOKEN='eyJ...'
# RENTAL_PUBLIC_URL='https://rental.example.com'
# CF_ACCESS_TEAM_DOMAIN='<team>.cloudflareaccess.com'
# CF_ACCESS_AUD='<Application Audience (AUD) tag>'
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rental_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    # Every command that reads or writes an account's data names the account.
    account = argparse.ArgumentParser(add_help=False)
    account.add_argument("--account", type=int, required=True, metavar="ID",
                         help="the account to work in (its id in the accounts table)")

    for job, (help_text, params) in runner.JOBS.items():
        cmd = sub.add_parser(job, help=help_text, parents=[account])
        for p in params:
            flag = "--" + p.name.replace("_", "-")
            if p.kind == "bool":
                cmd.add_argument(flag, dest=p.name, action="store_true", help=p.help)
            else:
                cmd.add_argument(flag, dest=p.name, required=p.required, help=p.help)

    sub.add_parser("gmail-auth", help="one-time Gmail read-only consent (opens a browser)")

    add = sub.add_parser("add-expense", help="record an expense that didn't arrive by email",
                         parents=[account])
    add.add_argument("--amount", type=Decimal, required=True)
    add.add_argument("--date", type=date.fromisoformat, required=True)
    add.add_argument("--category", required=True,
                     help="a Schedule E category, or a type added on the Expenses page")
    add.add_argument("--vendor")
    add.add_argument("--description")
    add.add_argument("--property-id", type=int, help="omit for an LLC-wide expense")
    add.add_argument("--receipt", help="path to a receipt file, relative to artifacts/")

    imp = sub.add_parser("import-document", parents=[account],
                         help="save a lease or LLC document's facts (see the import-document skill)")
    imp.add_argument("file", type=Path, help="the document (PDF, MD or TXT)")
    imp.add_argument("--data", type=Path, required=True, help="JSON facts extracted from it")
    imp.add_argument("--apply", action="store_true",
                     help="save; without it, only preview what would change")

    msk = sub.add_parser("mask", help="show the masked text of a file: all of it that Claude "
                                      "is sent. Also saved beside the file as <name>.masked.txt")
    msk.add_argument("file", type=Path, help="a PDF, picture, TXT, CSV, MD, OFX or QFX file")

    res = sub.add_parser("restore-backup", parents=[account],
                         help="load a backup zip into an empty database and put its files back")
    res.add_argument("file", type=Path, help="a zip from artifacts/backups/")
    res.add_argument("--overwrite", action="store_true",
                     help="replace files on disk that differ from the backup")

    sub.add_parser("init-env",
                   help="create the env file and generate its random secrets")

    new = sub.add_parser("create-account", help="add an account (one landlord's data) and its owner")
    new.add_argument("--name", required=True)
    new.add_argument("--owner-email", required=True,
                     help="the owner's email, as Cloudflare Access signs them in")
    new.add_argument("--admin", action="store_true",
                     help="also make the owner the platform admin (Settings and Prompts pages)")

    mem = sub.add_parser("add-member", parents=[account],
                         help="give an email access to an account, or change its role")
    mem.add_argument("--email", required=True)
    mem.add_argument("--role", choices=db.ROLES, required=True)
    mem.add_argument("--admin", action="store_true",
                     help="also make them the platform admin (Settings and Prompts pages)")

    sub.add_parser("seed-demo", parents=[account],
                   help="fill an empty account with made-up demo data")

    sub.add_parser("move-to-accounts", parents=[account],
                   help="one time: move artifacts/, reference/ and memory.md into the account")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if getattr(args, "account", None) is not None:
        db.current_account.set(args.account)

    if args.command == "gmail-auth":
        gmail.authorize_interactive(gmail_client_secrets_path(), gmail_token_path())
        print(f"Saved Gmail token to {gmail_token_path()}")
        return 0

    if args.command == "mask":
        return _mask(args.file)

    if args.command == "restore-backup":
        return _restore_backup(args.file, args.overwrite)

    if args.command == "init-env":
        return _init_env()

    if args.command == "create-account":
        return _create_account(database_url(SecretStore.from_env().load()), args.name,
                               args.owner_email.strip().lower(), args.admin)

    # The database URL and keys saved on the Settings page are in the env file.
    settings = load_settings(SecretStore.from_env().load())

    if args.command == "import-document":
        return _import_document(settings.db_url, args.file, args.data, args.apply)

    if args.command == "add-member":
        email = args.email.strip().lower()
        with db.connect(settings.db_url) as conn:
            db.set_member(conn, email, args.role)
            if args.admin:
                db.make_admin(conn, email)
        print(f"{args.email} is now {args.role} of account {args.account}"
              + (" and the platform admin." if args.admin else "."))
        return 0

    if args.command == "move-to-accounts":
        return _move_to_accounts(settings.db_url, args.account)

    if args.command == "seed-demo":
        with db.connect(settings.db_url) as conn:
            try:
                demo.seed(conn, date.today())
            except ValueError as exc:
                print(f"Not seeded: {exc}", file=sys.stderr)
                return 1
        print(f"Added the demo property, lease, payments and reminders to account {args.account}.")
        return 0

    if args.command in runner.JOBS:
        try:
            params = runner.parse_params(args.command, vars(args))
        except ValueError as exc:
            parser.error(str(exc))
        outcome = asyncio.run(runner.run_job(args.command, params, settings))
        for line in outcome.summary:
            print(line)
        for path in outcome.outputs:
            print(f"Wrote {path}")
        return 0 if outcome.ok else 1

    if args.command == "add-expense":
        if args.amount <= 0:
            parser.error("--amount must be positive")
        with db.connect(settings.db_url) as conn:
            known = categories.load(conn)
            if args.category not in known:
                parser.error(f"--category must be one of {', '.join(known)}")
            db.insert_expense(
                conn,
                property_id=args.property_id,
                amount=args.amount,
                spent_on=args.date,
                vendor=args.vendor,
                description=args.description,
                category=args.category,
                receipt_path=args.receipt,
                message_id=None,
                needs_review=False,
            )
        print("Expense recorded.")
        return 0

    return 2


def _init_env() -> int:
    """Create the env file, or add what is missing. Values already in it are never changed."""
    path = env_file_path()
    have = envfile.read(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_text(ENV_FILE_HEADER)
    changes = {name: secrets.token_hex(32) for name in GENERATED if not have.get(name)}
    envfile.update(path, changes)
    print(f"{path}: added {', '.join(changes)}." if changes else f"{path}: nothing was missing.")
    return 0


def _restore_backup(file: Path, overwrite: bool) -> int:
    # The owner's login, given for this one run and never stored: the app's own role can't
    # reset ID counters, and a restore may be the first thing done on a new database.
    db_url = os.environ.get("RESTORE_DB_URL")
    if not db_url:
        print("Set RESTORE_DB_URL to the database owner's connection string.", file=sys.stderr)
        return 1
    if not file.is_file():
        print(f"No such file: {file}", file=sys.stderr)
        return 1
    try:
        r = backup.restore(file, db_url, artifacts_dir(), overwrite)
    except (RuntimeError, psycopg.Error, zipfile.BadZipFile, KeyError) as exc:
        print(f"Not restored: {exc}", file=sys.stderr)
        return 1
    print(f"Restored {r.tables} tables ({r.rows:,} rows).")
    print(f"Files: {r.written} written, {r.unchanged} already there.")
    if r.traces_skipped:
        print("This backup holds Phoenix traces (traces/phoenix.db). They were left in "
              "the zip; see SETUP.md.")
    if r.memory_skipped:
        print("This backup is from before accounts and holds memory/memory.md. It was left in "
              "the zip; paste it on the Memory page if you need it.")
    if r.different:
        print(f"{len(r.different)} file(s) on disk differ from the backup and were kept "
              "(run again with --overwrite to replace them):")
        for name in r.different:
            print(f"- {name}")
    return 0


def _create_account(db_url: str, name: str, owner_email: str, admin: bool) -> int:
    with db.connect_platform(db_url) as conn:
        account_id = db.create_account(conn, name)
    db.current_account.set(account_id)
    with db.connect(db_url) as conn:
        db.set_member(conn, owner_email, "owner")
        if admin:
            db.make_admin(conn, owner_email)
    print(f"Created account {account_id}, {name!r}, owned by {owner_email}. Add that email to "
          "the Cloudflare Access policy too (SETUP.md, section 2.2).")
    return 0


def _move_to_accounts(db_url: str, account_id: int) -> int:
    """Move the files of the app's single-owner days into this account: everything in
    artifacts/ and reference/ goes to their account folder, and memory/memory.md to the
    account's memory. Nothing is overwritten; running it again does nothing."""
    folder = account_folder(account_id)
    for root in (artifacts_root(), reference_root()):
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            # Other accounts' folders, and .gitkeep, stay where they are.
            if entry.name.startswith(("account-", ".")):
                continue
            target = root / folder / entry.name
            if target.exists():
                print(f"Kept {entry}: {target} already exists.")
                continue
            target.parent.mkdir(exist_ok=True)
            entry.rename(target)
            print(f"Moved {entry} to {target}")
    old_memory = Path("memory/memory.md")
    with db.connect(db_url) as conn:
        if db.account_memory(conn) is None and old_memory.is_file():
            memory.write(conn, old_memory.read_text())
            print(f"Copied {old_memory} into account {account_id}'s memory.")
    return 0


def _mask(file: Path) -> int:
    if not file.is_file():
        print(f"No such file: {file}", file=sys.stderr)
        return 1
    try:
        text = pii.masked_file(file)
    except local_text.Unreadable as exc:
        print(f"Not read, so nothing from it would be sent: {exc}", file=sys.stderr)
        return 1
    print(text)
    print(f"\nMasked: {pii.summary(text) or 'nothing'}. Saved as {pii.masked_copy(file)}",
          file=sys.stderr)
    return 0


def _import_document(db_url: str, file: Path, data_path: Path, apply: bool) -> int:
    if not file.is_file():
        print(f"No such file: {file}", file=sys.stderr)
        return 1
    with db.connect(db_url) as conn:
        try:
            data = doc_import.validate(json.loads(data_path.read_text()), categories.load(conn))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"Invalid facts in {data_path}: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(data, indent=2))
        try:
            lines = doc_import.apply(conn, data, file)
        except ValueError as exc:
            conn.rollback()
            print(f"Not saved: {exc}", file=sys.stderr)
            return 1
        if apply:
            conn.commit()
        else:
            conn.rollback()  # preview: run the same writes, then undo them
    print("\nSaved:" if apply else "\nPreview (nothing saved; run again with --apply):")
    for line in lines:
        print(f"- {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
