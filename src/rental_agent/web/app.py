"""Web UI: run jobs, browse results, manage secrets. Start with `make up` (Docker).

Security: sign-in is Cloudflare Access, every request needs its signed JWT (web/auth.py),
POSTs must come from this site (Origin check), scripts only from this app's own static files
(strict CSP, no inline script), model output rendered as escaped Markdown with http(s)/mailto
links only, secrets never rendered back, file downloads limited to artifacts/.
docker-compose publishes no port: the only way in is the Cloudflare Tunnel, which reaches the
app over HTTPS inside Docker (uvicorn's own TLS, see the Dockerfile).
"""

import asyncio
import contextlib
import hashlib
import html
import os
import re
import secrets as pysecrets
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

import markdown
import psycopg
from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from rental_agent import (
    attention,
    categories,
    db,
    gmail,
    move_out,
    property_tax,
    renewal,
    runner,
)
from rental_agent.config import MODELS, artifacts_dir, reference_dir, setting
from rental_agent.jobs import rent_research
from rental_agent.jobs.lease import NOTICE_DAYS, long_date
from rental_agent.web import chat_views, move_out_views, reminder_views, review_views
from rental_agent.web.auth import JWT_HEADER, AccessVerifier
from rental_agent.web.jobs import JobManager, fail_stale_runs, scheduler
from rental_agent.web.secrets import GMAIL_TOKEN, SECRETS, SecretStore

HERE = Path(__file__).parent
PUBLIC_PATHS = {"/healthz"}   # Docker's healthcheck, from inside the container
# The env file's settings are the platform's, not an account's: only the admin changes them.
ADMIN_PATHS = ("/settings", "/oauth/", "/prompts")
OWNER_PATHS = ("/members",)
SWITCH_ACCOUNT = "/account"   # the one POST a viewer may send
OAUTH_TTL_SECONDS = 600
RECENT_RUNS = 10     # runs listed on the Jobs page before "Show all runs"
ALL_RUNS = 200
# ".txt": the masked copy of an attachment (pii.masked_file), shown as plain text.
INLINE_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".txt"}


def create_app(store: SecretStore | None = None, manager: JobManager | None = None,
               chats: chat_views.ChatManager | None = None,
               members: Callable[[str], db.Member | None] | None = None) -> FastAPI:
    store = store or SecretStore.from_env()
    manager = manager or JobManager(store)
    chats = chats or chat_views.ChatManager(store)
    access = AccessVerifier.from_settings()

    def lookup(email: str) -> db.Member | None:
        with db.connect_platform(manager.db_url()) as conn:
            return db.member(conn, email)

    members = members or lookup
    public_url = os.environ.get("RENTAL_PUBLIC_URL", "http://localhost:8080").rstrip("/")
    public = urlparse(public_url)
    if public.scheme == "http" and public.hostname in ("localhost", "127.0.0.1"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"   # Google allows http only on loopback

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        # The DB may not be configured yet; then there's nothing to clean up.
        with contextlib.suppress(Exception):
            fail_stale_runs(manager)
        task = asyncio.create_task(scheduler(manager))
        yield
        task.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    # Session cookies are signed with a key derived from RENTAL_SECRET_KEY (in the env file),
    # so logins survive restarts; a random key is used if none is configured (tests).
    secret_key = setting("RENTAL_SECRET_KEY")
    session_key = hashlib.sha256(b"session:" + secret_key.encode()).hexdigest() if secret_key \
        else pysecrets.token_hex(32)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["money"] = lambda v: "-" if v is None else f"${v:,.2f}"
    templates.env.filters["long_date"] = long_date
    oauth_flows: dict[str, tuple[float, object]] = {}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if request.method == "POST" and not _same_origin(request):
            return Response("Cross-site request blocked", status_code=403)
        if path not in PUBLIC_PATHS:
            # In a thread: the first request, and any after Cloudflare rotates its keys,
            # fetches the team's public keys.
            email = await asyncio.to_thread(access.email, request.headers.get(JWT_HEADER, ""))
            if not email:
                return PlainTextResponse(f"Not signed in. Open {public_url}: Cloudflare Access "
                                         "signs you in there.", status_code=401)
            try:
                member = await asyncio.to_thread(members, email)
            except (RuntimeError, psycopg.Error) as exc:
                return PlainTextResponse(
                    f"Can't check your access: {_reason(exc)}. Set RENTAL_DB_URL in the env "
                    "file (SETUP.md, section 3.5), then run `make up`.", status_code=503)
            if member is None or not member.accounts:
                return PlainTextResponse(f"{email} isn't a member of any account. Ask an "
                                         "account's owner to add you.", status_code=403)
            # The account picked in the sidebar, if this user still belongs to it.
            account_id = request.session.get("account_id")
            if account_id not in member.accounts:
                account_id = min(member.accounts)
            role = member.accounts[account_id][1]
            if path.startswith(ADMIN_PATHS) and not member.is_admin:
                return PlainTextResponse("Only the platform admin can open this page.",
                                         status_code=403)
            if path.startswith(OWNER_PATHS) and role != "owner":
                return PlainTextResponse("Only the account's owners can open this page.",
                                         status_code=403)
            if request.method == "POST" and role == "viewer" and path != SWITCH_ACCOUNT:
                return PlainTextResponse("You can view this account but not change it.",
                                         status_code=403)
            request.state.member, request.state.account_id = member, account_id
            request.state.role = role
            # Every database connection and file path of this request is this account's.
            db.current_account.set(account_id)
        response = await call_next(request)
        # A file shown in the browser's viewer sets its own policy (see download()).
        response.headers.setdefault("Content-Security-Policy", (
            "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; "
            "img-src 'self'; form-action 'self' "
            "https://accounts.google.com; frame-ancestors 'none'; base-uri 'none'"))
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    # Added after `guard`, so it runs first and request.session is ready inside guard.
    # The session cookie only carries flash messages and the pending Gmail sign-in, not who
    # is signed in (that is the Access JWT on each request).
    # "lax", not "strict": Google sends the browser back to /oauth/gmail/callback from another
    # site, and a strict cookie is left out of that request, so the callback would not find
    # its pending sign-in. Lax sends the cookie only on such top-level GETs; every POST is still
    # refused unless it comes from this site (_same_origin).
    # Served over HTTPS, the cookie is marked Secure, so the browser never sends it over http.
    app.add_middleware(SessionMiddleware, secret_key=session_key, same_site="lax",
                       max_age=12 * 3600, https_only=public.scheme == "https")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def page(request: Request, name: str, **ctx) -> HTMLResponse:
        flash = request.session.pop("flash", None)
        if "chats" not in ctx:
            ctx["chats"] = sidebar_chats()
        busy = manager.busy(request.state.account_id)
        return templates.TemplateResponse(request, name, {"flash": flash, "busy": busy,
                                                          "nav": name, **ctx})

    def sidebar_chats() -> list[dict]:
        """The chat history every page shows in its sidebar. Empty when the database can't be
        read: the page still has to render, and Settings is where the owner fixes that."""
        conn, _ = connect()
        if not conn:
            return []
        try:
            with conn:
                return db.chats_list(conn)
        except psycopg.Error:
            return []

    def flash(request: Request, message: str, kind: str = "ok") -> None:
        request.session["flash"] = {"message": message, "kind": kind}

    def connect():
        """Open the database, or return (None, reason) so pages can explain what's missing."""
        try:
            return db.connect(manager.settings().db_url), None
        except RuntimeError as exc:
            return None, str(exc)
        except psycopg.Error as exc:
            return None, f"Can't reach the database: {exc.__class__.__name__}"

    @app.get("/healthz", response_class=PlainTextResponse)
    async def healthz():
        return "ok"

    @app.post(SWITCH_ACCOUNT)
    async def switch_account(request: Request, account_id: int = Form()):
        if account_id not in request.state.member.accounts:
            raise HTTPException(404)
        request.session["account_id"] = account_id
        return RedirectResponse("/", status_code=303)

    @app.get("/members", response_class=HTMLResponse)
    async def members_page(request: Request):
        conn, db_error = connect()
        rows = []
        if conn:
            with conn:
                rows = db.members(conn)
        return page(request, "members.html", members=rows, roles=db.ROLES, db_error=db_error)

    @app.post("/members")
    async def save_member(request: Request, email: str = Form(""), role: str = Form("")):
        email = email.strip().lower()
        if "@" not in email or role not in db.ROLES:
            flash(request, "Give an email address and a role.", "error")
        elif email == request.state.member.email:
            flash(request, "You can't change your own role.", "error")
        elif conn := connect()[0]:
            with conn:
                db.set_member(conn, email, role)
            flash(request, f"{email} is now {role}. Add the email to the Cloudflare Access "
                           "policy too, or they can't sign in.")
        return RedirectResponse("/members", status_code=303)

    @app.post("/members/{user_id}/remove")
    async def remove_member(request: Request, user_id: int):
        if user_id == request.state.member.user_id:
            flash(request, "You can't remove yourself.", "error")
        elif conn := connect()[0]:
            with conn:
                db.remove_member(conn, user_id)
            flash(request, "Removed. They can't open this account any more.")
        return RedirectResponse("/members", status_code=303)

    @app.exception_handler(psycopg.errors.UndefinedColumn)
    @app.exception_handler(psycopg.errors.UndefinedTable)
    async def schema_out_of_date(request: Request, _exc: Exception):
        flash(request, "The database is missing a newer table or column. Run "
                       "supabase/schema.sql again in the Supabase SQL Editor (README section "
                       "3.2).", "error")
        return RedirectResponse("/settings", status_code=303)

    chat_views.register(app, store=store, jobs=manager, chats=chats, page=page, flash=flash,
                        connect=connect, render_markdown=render_markdown)
    review_views.register(app, page=page, flash=flash, connect=connect)
    move_out_views.register(app, flash=flash, connect=connect)
    reminder_views.register(app, page=page, flash=flash, connect=connect)

    # --- Dashboard ----------------------------------------------------------------------------

    @app.get("/dashboard", response_class=HTMLResponse)
    async def dashboard(request: Request):
        status = store.status()
        checklist = [
            ("Database URL", bool(status["RENTAL_DB_URL"])),
            ("Claude credentials", bool(status["ANTHROPIC_API_KEY"] or
                                        status["CLAUDE_CODE_OAUTH_TOKEN"])),
            ("Gmail connected", bool(status[GMAIL_TOKEN])),
        ]
        year = date.today().year
        conn, db_error = connect()
        totals, runs, claude_cost, needs_attention = None, [], None, None
        if conn:
            with conn:
                totals, runs = db.year_totals(conn, year), db.job_runs(conn, limit=8)
                claude_cost = db.month_claude_cost(conn, date.today())
                needs_attention = attention.items(conn, date.today())
        return page(request, "dashboard.html", checklist=checklist, db_error=db_error,
                    needs_attention=needs_attention, rent_check_day=attention.RENT_CHECK_DAY,
                    mortgage_check_day=attention.MORTGAGE_CHECK_DAY,
                    totals=totals, runs=runs, year=year, claude_cost=claude_cost,
                    claude_budget=_claude_budget(), today=date.today())

    # --- Jobs and runs --------------------------------------------------------------------------

    @app.get("/jobs", response_class=HTMLResponse)
    async def jobs_page(request: Request, job: str | None = None,
                        show_all: bool = Query(False, alias="all")):
        """Runs so far (newest first), then the forms that start a job."""
        conn, db_error = connect()
        runs = []
        if conn:
            with conn:
                runs = db.job_runs(conn, limit=ALL_RUNS if show_all else RECENT_RUNS,
                                   job=job or None)
        return page(request, "jobs.html", jobs=runner.JOBS, runs=runs, db_error=db_error,
                    job=job, show_all=show_all,
                    more=not show_all and len(runs) == RECENT_RUNS)

    @app.post("/jobs/{job}")
    async def start_job(request: Request, job: str):
        if job not in runner.JOBS:
            raise HTTPException(404)
        form = await request.form()
        # The Renewal and Property tax pages start jobs too; a job that can't start goes back
        # to where it came from.
        back = {"renewal": "/renewal", "property-tax": "/property-tax"}.get(form.get("back"),
                                                                           "/jobs")
        try:
            params = runner.parse_params(job, dict(form))
            run_id = await manager.start(job, params, request.state.account_id)
        except (ValueError, RuntimeError) as exc:
            flash(request, str(exc), "error")
            return RedirectResponse(back, status_code=303)
        except psycopg.Error as exc:
            flash(request, f"Database error: {exc.__class__.__name__}", "error")
            return RedirectResponse(back, status_code=303)
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    async def run_page(request: Request, run_id: int):
        conn, _ = connect()
        if not conn:
            # The Jobs page explains what's missing.
            return await jobs_page(request, job=None, show_all=False)
        with conn:
            run = db.job_run(conn, run_id)
            cost = db.job_run_cost(conn, run_id)
        if not run:
            raise HTTPException(404)
        return page(request, "run.html", run=run, cost=cost, models=MODELS)

    @app.post("/runs/{run_id}/save-research")
    async def save_dry_run_research(request: Request, run_id: int):
        """Remove the dry-run tag from a research-rent run: save its recommendation."""
        back = f"/runs/{run_id}"
        conn, db_error = connect()
        if not conn:
            flash(request, db_error, "error")
            return RedirectResponse(back, status_code=303)
        with conn:
            run = db.job_run(conn, run_id)
            if not run:
                raise HTTPException(404)
            reports = [p for p in run["outputs"] or []
                       if p.endswith(rent_research.DRY_RUN_SUFFIX + ".md")]
            if (run["job"] != "research-rent" or run["status"] != "success"
                    or not run["params"].get("dry_run") or not reports):
                flash(request, "Only a successful dry run of research-rent can be saved.", "error")
                return RedirectResponse(back, status_code=303)
            data_file = artifacts_dir() / Path(reports[0]).with_suffix(".json")
            # A later dry run for the same property and year writes the same files.
            if data_file.is_file() and datetime.fromtimestamp(data_file.stat().st_mtime, UTC) \
                    > run["finished_at"] + timedelta(seconds=5):
                flash(request, "A newer dry run replaced this report. Save from that run instead.",
                      "error")
                return RedirectResponse(back, status_code=303)
            try:
                final = rent_research.save_dry_run(manager.settings(), reports[0])
            except (ValueError, RuntimeError, psycopg.Error) as exc:
                flash(request, f"Not saved: {exc}", "error")
                return RedirectResponse(back, status_code=303)
            db.mark_research_saved(
                conn, run_id, final,
                f"Saved from this dry run on {date.today():%b %-d, %Y}; generate-lease will use "
                "this rent by default.")
            conn.commit()
        flash(request, "Recommendation saved. The report is no longer marked as a dry run.")
        return RedirectResponse(back, status_code=303)

    # --- Results ------------------------------------------------------------------------------

    @app.get("/rent", response_class=HTMLResponse)
    async def rent_page(request: Request, year: int | None = None):
        year = year or date.today().year
        conn, db_error = connect()
        rows = []
        if conn:
            with conn:
                rows = db.rent_payments_for_year(conn, year, include_removed=True)
        counted = [r["amount"] for r in rows if not r["removed_at"]]
        return page(request, "rent.html", rows=rows, total=sum(counted), count=len(counted),
                    year=year, db_error=db_error)

    @app.get("/mortgage", response_class=HTMLResponse)
    async def mortgage_page(request: Request, year: int | None = None):
        year = year or date.today().year
        conn, db_error = connect()
        rows = []
        if conn:
            with conn:
                rows = db.mortgage_payments_for_year(conn, year, include_removed=True)
        counted = [r["amount"] for r in rows if not r["removed_at"]]
        return page(request, "mortgage.html", rows=rows, total=sum(counted), count=len(counted),
                    year=year, db_error=db_error, check_day=attention.MORTGAGE_CHECK_DAY)

    @app.get("/expenses", response_class=HTMLResponse)
    async def expenses_page(request: Request, year: int | None = None):
        year = year or date.today().year
        conn, db_error = connect()
        rows, by_category, expense_categories = [], {}, []
        if conn:
            with conn:
                rows = db.expenses_list(conn, year, include_removed=True)
                expense_categories = categories.load(conn)
            for r in rows:
                if r["removed_at"]:
                    continue
                by_category[r["category"]] = by_category.get(r["category"], 0) + r["amount"]
        return page(request, "expenses.html", rows=rows, year=year, db_error=db_error,
                    by_category=sorted(by_category.items(), key=lambda kv: -kv[1]),
                    total=sum(by_category.values()), categories=expense_categories)

    @app.post("/expense-types")
    async def add_expense_type(request: Request, name: str = Form(""), year: int = Form(0)):
        back = f"/expenses?year={year}" if year else "/expenses"
        conn, db_error = connect()
        if not conn:
            flash(request, db_error, "error")
            return RedirectResponse(back, status_code=303)
        with conn:
            try:
                added = categories.add(conn, name)
            except ValueError as exc:
                flash(request, f"Not added: {exc}", "error")
                return RedirectResponse(back, status_code=303)
            conn.commit()
        flash(request, f"Added the type '{added.replace('_', ' ')}'. "
                       "Choose it in an expense's Category list.")
        return RedirectResponse(back, status_code=303)

    @app.get("/research", response_class=HTMLResponse)
    async def research_page(request: Request):
        conn, db_error = connect()
        rows = []
        if conn:
            with conn:
                rows = db.rent_research_list(conn)
        return page(request, "research.html", rows=rows, db_error=db_error)

    @app.get("/report/{path:path}", response_class=HTMLResponse)
    async def report_page(request: Request, path: str):
        file = _artifact(path)
        if file.suffix != ".md":
            raise HTTPException(404)
        body = render_markdown(file.read_text())
        return page(request, "report.html", title=file.stem, body=body, path=path)

    @app.get("/leases", response_class=HTMLResponse)
    async def leases_page(request: Request):
        conn, db_error = connect()
        rows, props, move_outs, candidates = [], [], [], []
        if conn:
            with conn:
                rows, props = db.leases_list(conn), db.properties_list(conn)
                move_outs = move_out.load(conn, date.today())
                candidates = move_out.candidates(conn)
        return page(request, "leases.html", rows=rows, props=props, db_error=db_error,
                    move_outs=move_outs, candidates=candidates,
                    deadline_days=move_out.DEADLINE_DAYS, today=date.today())

    @app.get("/renewal", response_class=HTMLResponse)
    async def renewal_page(request: Request):
        """Each property's yearly renewal: its three steps, and a button for the next one."""
        conn, db_error = connect()
        renewals = []
        if conn:
            with conn:
                renewals = renewal.load(conn, date.today())
        return page(request, "renewal.html", renewals=renewals, db_error=db_error,
                    notice_days=NOTICE_DAYS,
                    lead_days=NOTICE_DAYS + renewal.RENEWAL_LEAD_DAYS)

    @app.get("/property-tax", response_class=HTMLResponse)
    async def property_tax_page(request: Request):
        """Each Collin County property's protest: the date that matters now, its three steps,
        and every date of the tax year."""
        conn, db_error = connect()
        seasons = []
        if conn:
            with conn:
                seasons = property_tax.load(conn, date.today())
        return page(request, "property_tax.html", seasons=seasons, db_error=db_error)

    @app.post("/property-tax/{property_id}/{year}")
    async def record_protest(request: Request, property_id: int, year: int):
        """Save the day the protest was filed or the hearing date; an empty date clears it.
        A form sends one of the two, and the other stays as it is."""
        back = RedirectResponse("/property-tax", status_code=303)
        form = await request.form()
        try:
            given = {name: date.fromisoformat(form[name]) if form[name].strip() else None
                     for name in ("filed_on", "hearing_date") if name in form}
        except ValueError:
            flash(request, "Not saved: that is not a date.", "error")
            return back
        conn, db_error = connect()
        if not conn:
            flash(request, db_error, "error")
            return back
        with conn:
            shown = {(s.property_id, s.year) for s in property_tax.load(conn, date.today())}
            if (property_id, year) not in shown:
                raise HTTPException(404)
            saved = db.tax_protest(conn, property_id, year) or {}
            db.record_tax_protest(
                conn, property_id, year,
                filed_on=given.get("filed_on", saved.get("filed_on")),
                hearing_date=given.get("hearing_date", saved.get("hearing_date")))
            conn.commit()
        flash(request, "Saved.")
        return back

    @app.get("/files/{path:path}")
    async def download(path: str):
        file = _artifact(path)
        # PDFs, images and text open in the browser's viewer; anything else downloads. The pages'
        # default-src 'none' policy would stop Chrome's PDF viewer, so these files only forbid
        # being embedded in other sites.
        if file.suffix.lower() in INLINE_SUFFIXES:
            return FileResponse(file, filename=file.name, content_disposition_type="inline",
                                headers={"Content-Security-Policy": "frame-ancestors 'none'"})
        return FileResponse(file, filename=file.name)

    # --- Settings -----------------------------------------------------------------------------

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request):
        return page(request, "settings.html", specs=SECRETS, status=store.status(),
                    redirect_uri=f"{public_url}/oauth/gmail/callback")

    @app.post("/settings/secret")
    async def save_secret(request: Request, name: str = Form(), value: str = Form()):
        try:
            if not value.strip():
                raise ValueError("Enter a value (use Remove to clear it).")
            store.set(name, value)
            flash(request, f"Saved {name}.")
        except ValueError as exc:
            flash(request, f"Not saved: {exc}", "error")
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/secret/delete")
    async def delete_secret(request: Request, name: str = Form()):
        store.delete(name)
        flash(request, f"Removed {name}.")
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/test-db")
    async def test_db(request: Request):
        conn, db_error = connect()
        if conn:
            with conn:
                db.ping(conn)
            flash(request, "Database connection works.")
        else:
            flash(request, db_error, "error")
        return RedirectResponse("/settings", status_code=303)

    @app.post("/oauth/gmail/start")
    async def gmail_start(request: Request):
        client = store.load().get("GMAIL_CLIENT_CONFIG")
        if not client:
            flash(request, "Paste the Gmail OAuth client JSON first.", "error")
            return RedirectResponse("/settings", status_code=303)
        url, state, flow = gmail.start_web_flow(client, f"{public_url}/oauth/gmail/callback")
        now = time.time()
        for key in [k for k, (t, _) in oauth_flows.items() if now - t > OAUTH_TTL_SECONDS]:
            oauth_flows.pop(key)
        oauth_flows[state] = (now, flow)
        return RedirectResponse(url, status_code=303)

    @app.get("/oauth/gmail/callback")
    async def gmail_callback(request: Request, state: str = "", error: str | None = None):
        entry = oauth_flows.pop(state, None)
        if error or not entry or time.time() - entry[0] > OAUTH_TTL_SECONDS:
            flash(request, f"Gmail not connected: {error or 'sign-in expired, try again'}", "error")
            return RedirectResponse("/settings", status_code=303)
        try:
            token = gmail.finish_web_flow(entry[1], str(request.url))
            store.set(GMAIL_TOKEN, token)
            flash(request, "Gmail connected (read-only).")
        except Exception as exc:  # noqa: BLE001 — show the reason, keep secrets out of it
            flash(request, f"Gmail not connected: {exc.__class__.__name__}", "error")
        return RedirectResponse("/settings", status_code=303)

    return app


_HREF = re.compile(r'href="([^"]*)"')


def render_markdown(text: str) -> str:
    """Markdown for model-written or web-sourced text. Escapes HTML first so nothing in the
    text becomes markup, then keeps only http(s), mailto and in-app links."""
    out = markdown.markdown(html.escape(text, quote=False),
                            extensions=["tables", "fenced_code", "sane_lists"])

    def link(m: re.Match) -> str:
        url = html.unescape(m.group(1))
        if re.match(r"(https?:|mailto:|/(?!/))", url):
            return f'href="{m.group(1)}" rel="noopener noreferrer" target="_blank"'
        return 'href="#"'

    return _HREF.sub(link, out)


def _claude_budget() -> Decimal | None:
    """Optional monthly Claude budget in USD (RENTAL_CLAUDE_MONTHLY_BUDGET) for the cost meter."""
    raw = os.environ.get("RENTAL_CLAUDE_MONTHLY_BUDGET", "").strip()
    try:
        budget = Decimal(raw) if raw else None
    except InvalidOperation:
        return None
    return budget if budget and budget > 0 else None


def _reason(exc: Exception) -> str:
    """Why the database can't be used, without its connection details."""
    if isinstance(exc, RuntimeError):
        return str(exc)
    return f"can't reach the database ({exc.__class__.__name__})"


def _same_origin(request: Request) -> bool:
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        return False
    return urlparse(source).netloc == request.headers.get("host")


def _artifact(path: str) -> Path:
    """A file under artifacts/ or, like an original lease's pdf_path, under reference/."""
    for base in (artifacts_dir().resolve(), reference_dir().resolve()):
        file = (base / path).resolve()
        if file.is_relative_to(base) and file.is_file():
            return file
    raise HTTPException(404)
