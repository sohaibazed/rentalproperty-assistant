"""The Reminders page: the owner's dated obligations, and the forms that add, change, finish
or remove one. Nothing here pays or files anything."""

from datetime import date

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from rental_agent import db, reminders
from rental_agent.jobs.lease import long_date

BACK = "/reminders"


def register(app: FastAPI, *, page, flash, connect) -> None:

    async def act(request: Request, action) -> RedirectResponse:
        """Run one form's `action(conn, form, today)` and go back to the page with its
        message. A ValueError is shown to the owner and nothing is saved."""
        back = RedirectResponse(BACK, status_code=303)
        form = dict(await request.form())
        conn, db_error = connect()
        if not conn:
            flash(request, db_error, "error")
            return back
        with conn:
            try:
                message = action(conn, form, date.today())
            except ValueError as exc:
                conn.rollback()
                flash(request, f"Not saved: {exc}.", "error")
                return back
            conn.commit()
        flash(request, message)
        return back

    def open_reminder(conn, reminder_id: int, today: date) -> reminders.Reminder:
        for found in reminders.load(conn, today):
            if found.id == reminder_id:
                return found
        raise HTTPException(404)

    def columns(conn, form: dict) -> dict:
        return reminders.validate(form, {p.id for p in db.load_properties(conn)})

    @app.get("/reminders", response_class=HTMLResponse)
    async def reminders_page(request: Request):
        conn, db_error = connect()
        rows, properties = [], []
        if conn:
            with conn:
                rows = reminders.load(conn, date.today())
                properties = db.load_properties(conn)
        return page(request, "reminders.html", rows=rows, properties=properties,
                    db_error=db_error, repeats=list(reminders.REPEATS),
                    default_lead_days=reminders.DEFAULT_LEAD_DAYS,
                    llc_label=reminders.LLC_LABEL)

    @app.post("/reminders")
    async def add_reminder(request: Request):
        def action(conn, form, today):
            saved = columns(conn, form)
            db.insert_reminder(conn, **saved)
            return f"Added '{saved['title']}', due on {long_date(saved['due_on'])}."
        return await act(request, action)

    @app.post("/reminders/{reminder_id}")
    async def change_reminder(request: Request, reminder_id: int):
        def action(conn, form, today):
            open_reminder(conn, reminder_id, today)
            db.update_reminder(conn, reminder_id, **columns(conn, form))
            return "Saved."
        return await act(request, action)

    @app.post("/reminders/{reminder_id}/done")
    async def finish_reminder(request: Request, reminder_id: int):
        def action(conn, form, today):
            found = open_reminder(conn, reminder_id, today)
            following = reminders.mark_done(conn, found)
            if following is None:
                return f"'{found.title}' is done and closed."
            return f"'{found.title}' is done. It is next due on {long_date(following)}."
        return await act(request, action)

    @app.post("/reminders/{reminder_id}/remove")
    async def remove_reminder(request: Request, reminder_id: int):
        def action(conn, form, today):
            found = open_reminder(conn, reminder_id, today)
            db.close_reminder(conn, reminder_id)
            return f"Removed '{found.title}'."
        return await act(request, action)
