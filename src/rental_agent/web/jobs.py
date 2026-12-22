"""Runs jobs in the background (one at a time per account, at most MAX_RUNNING in all),
records them in job_runs, and schedules, for every account, the email sync, a daily backup and
the rent research that opens each lease renewal, plus a daily database ping."""

import asyncio
import contextvars
import json
import logging
import os
import traceback
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from rental_agent import db, renewal, runner
from rental_agent.config import Settings, database_url, load_settings
from rental_agent.web.secrets import SecretStore

log = logging.getLogger(__name__)

MAX_LOG_CHARS = 200_000
MAX_RUNNING = 2      # jobs running at once across all accounts: they share this Mac and one API key

RunFn = Callable[[str, dict[str, Any], Settings], Awaitable[runner.Outcome]]


class _Capture(logging.Handler):
    def __init__(self, account_id: int, run_id: int) -> None:
        super().__init__(logging.INFO)
        self.addFilter(lambda record: (db.current_account.get(None),
                                       db.current_job_run.get()) == (account_id, run_id))
        self.lines: list[str] = []
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


class JobManager:
    def __init__(self, store: SecretStore, run_fn: RunFn = runner.run_job):
        self.store = store
        self.run_fn = run_fn
        # Jobs log progress at INFO (message ids and outcomes only); keep it for the run log.
        logging.getLogger("rental_agent").setLevel(logging.INFO)
        self._locks: dict[int, asyncio.Lock] = {}      # one job at a time in each account
        self._running = asyncio.Semaphore(MAX_RUNNING)
        self.tasks: set[asyncio.Task] = set()

    def settings(self) -> Settings:
        """The current account's settings (db.current_account)."""
        return load_settings(self.store.load())

    def db_url(self) -> str:
        return database_url(self.store.load())

    def busy(self, account_id: int) -> bool:
        lock = self._locks.get(account_id)
        return lock is not None and lock.locked()

    async def start(self, job: str, params: dict[str, Any], account_id: int,
                    trigger: str = "manual") -> int:
        """Record the run and start it in the background; returns the job_runs id."""
        if self.busy(account_id):
            raise RuntimeError("Another job is running in this account; wait for it to finish.")
        # The job runs in a context of its own with its account set, whoever started it.
        context = contextvars.copy_context()
        context.run(db.current_account.set, account_id)
        settings = context.run(self.settings)
        run_id = context.run(self._record_start, settings.db_url, job, params, trigger)
        lock = self._locks.setdefault(account_id, asyncio.Lock())
        await lock.acquire()
        task = asyncio.create_task(self._run(run_id, job, params, settings, lock), context=context)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return run_id

    @staticmethod
    def _record_start(db_url: str, job: str, params: dict[str, Any], trigger: str) -> int:
        with db.connect(db_url) as conn:
            return db.start_job_run(conn, job, json.dumps(params, default=str), trigger)

    async def _run(self, run_id: int, job: str, params: dict[str, Any], settings: Settings,
                   lock: asyncio.Lock) -> None:
        capture = _Capture(db.current_account.get(), run_id)
        root = logging.getLogger()
        root.addHandler(capture)
        # This task has its own context, and to_thread copies it into the job's thread, so
        # every Claude call the job makes is logged against this run and this account.
        db.current_job_run.set(run_id)
        try:
            # Own thread + event loop: jobs make blocking calls (Gmail, Postgres)
            # that would otherwise freeze the web pages while they run.
            async with self._running:
                outcome = await asyncio.to_thread(asyncio.run, self.run_fn(job, params, settings))
            ok, summary = outcome.ok, "\n".join(outcome.summary)
            outputs = [_relative(p, settings.artifacts_dir) for p in outcome.outputs]
        except Exception as exc:  # noqa: BLE001 — any failure is recorded on the run
            ok, summary, outputs = False, f"{type(exc).__name__}: {exc}", []
            capture.lines.append(traceback.format_exc())
        finally:
            root.removeHandler(capture)
            lock.release()
        text = "\n".join(capture.lines)[-MAX_LOG_CHARS:]
        try:
            with db.connect(settings.db_url) as conn:
                db.finish_job_run(conn, run_id, ok=ok, summary=summary, outputs=outputs, log=text)
        except Exception:
            log.exception("could not record the end of run %s", run_id)


def _relative(path: Path, base: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(base.resolve()))
    except ValueError:
        return str(path)


def fail_stale_runs(manager: JobManager) -> None:
    """At startup: mark every account's runs that were cut off by a restart as failed."""
    db_url = manager.db_url()
    with db.connect_platform(db_url) as conn:
        accounts = db.account_ids(conn)
    for account_id in accounts:
        token = db.current_account.set(account_id)
        try:
            with db.connect(db_url) as conn:
                db.fail_stale_job_runs(conn)
        finally:
            db.current_account.reset(token)


async def scheduler(manager: JobManager, interval_seconds: int = 3600) -> None:
    """Hourly: ping the database; for every account, back up and run sync-email once a day
    and start rent research once when a lease renewal opens."""
    if os.environ.get("RENTAL_SCHEDULER", "on") == "off":
        return
    pinged: date | None = None
    while True:
        try:
            await _tick(manager, pinged)
            pinged = date.today()
        except Exception:
            log.exception("scheduler tick failed")
        await asyncio.sleep(interval_seconds)


async def _tick(manager: JobManager, pinged: date | None) -> None:
    if "RENTAL_DB_URL" not in manager.store.load():
        return
    today = date.today()
    with db.connect_platform(manager.db_url()) as conn:
        if pinged != today:
            db.ping(conn)
        accounts = db.account_ids(conn)
    for account_id in accounts:
        token = db.current_account.set(account_id)
        try:
            await _tick_account(manager, account_id, today)
        except Exception:
            log.exception("scheduler tick failed for account %s", account_id)
        finally:
            db.current_account.reset(token)


async def _tick_account(manager: JobManager, account_id: int, today: date) -> None:
    settings = manager.settings()
    with db.connect(settings.db_url) as conn:
        last = db.last_job_run(conn, "sync-email", "schedule")
        last_backup = db.last_job_run(conn, "backup", "schedule")

    # Once a day, before the sync, so there is a copy from before new rows are written. It
    # takes seconds; the sync starts at the next tick.
    backed_up = last_backup is not None \
        and last_backup["started_at"].astimezone().date() == today     # the database stores UTC
    if not backed_up and not manager.busy(account_id):
        await manager.start("backup", {}, account_id, trigger="schedule")

    # Only an account with a Gmail connection syncs (config.GMAIL_ACCOUNT, for now).
    already_today = last is not None and _as_date(last["started_at"]) == today
    if not already_today and settings.gmail_token and not manager.busy(account_id):
        await manager.start("sync-email", {"since": None, "dry_run": False}, account_id,
                            trigger="schedule")

    # After the sync, so a problem here never holds the sync back. One job runs at a time in
    # an account: if the sync just started, the research waits for the next tick.
    if settings.claude_env and not manager.busy(account_id):
        with db.connect(settings.db_url) as conn:
            research = renewal.research_to_start(conn, today)
        if research:
            await manager.start("research-rent", research, account_id, trigger="schedule")


def _as_date(value: datetime | date) -> date:
    return value.date() if isinstance(value, datetime) else value
