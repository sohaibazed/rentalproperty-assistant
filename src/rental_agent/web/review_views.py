"""Review pages: the list of flagged rent payments, expenses and mortgage payments, and the
page that edits, confirms, removes or restores one row."""

from datetime import date

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from rental_agent import categories, corrections, db, email_review

SECTIONS = {"rent": "/rent", "expense": "/expenses", "mortgage": "/mortgage"}


def register(app: FastAPI, *, page, flash, connect) -> None:

    @app.get("/review", response_class=HTMLResponse)
    async def review_page(request: Request):
        conn, db_error = connect()
        rent, expenses, mortgage, pending, properties, expense_categories = [], [], [], [], [], []
        if conn:
            with conn:
                rent, expenses = db.rent_payments_to_review(conn), db.expenses_to_review(conn)
                mortgage = db.mortgage_payments_to_review(conn)
                pending = db.pending_emails(conn)
                properties = db.properties_list(conn)
                expense_categories = categories.load(conn)
        return page(request, "review.html", rent=rent, expenses=expenses, mortgage=mortgage,
                    pending=pending, properties=properties, categories=expense_categories,
                    db_error=db_error)

    @app.post("/review/email")
    async def resolve_email(request: Request):
        form = dict(await request.form())
        conn, db_error = connect()
        if not conn:
            flash(request, db_error, "error")
            return RedirectResponse("/review", status_code=303)
        try:
            with conn:
                email_review.resolve(conn, str(form.get("message_id") or ""),
                                     form.get("action"), form,
                                     request.state.member.email, date.today())
                conn.commit()
        except email_review.MissingProposal:
            raise HTTPException(404) from None
        except ValueError as exc:
            flash(request, f"Not saved: {exc}", "error")
        else:
            flash(request, "Email review saved.")
        return RedirectResponse("/review", status_code=303)

    def row_routes(kind: str, base: str) -> None:
        def back_url(row: dict, back: str) -> str:
            """Where to go after the row page: the review list, or the row's year."""
            if back == "review":
                return "/review"
            on = row["spent_on"] if kind == "expense" else row["paid_on"]
            return f"{base}?year={on.year}"

        @app.get(base + "/{row_id}", response_class=HTMLResponse)
        async def row_page(request: Request, row_id: int, back: str = ""):
            conn, db_error = connect()
            if not conn:
                flash(request, db_error, "error")
                return RedirectResponse(base, status_code=303)
            with conn:
                row = corrections.load(conn, kind, row_id)
                properties = db.properties_list(conn)
                expense_categories = categories.load(conn)
            if not row:
                raise HTTPException(404)
            return page(request, "row_edit.html", kind=kind, row=row,
                        v=corrections.values(kind, row), properties=properties,
                        categories=expense_categories, back=back,
                        back_url=back_url(row, back), today=date.today())

        @app.post(base + "/{row_id}")
        async def act_on_row(request: Request, row_id: int):
            form = dict(await request.form())
            action, back = form.get("action"), str(form.get("back") or "")
            here = f"{base}/{row_id}" + ("?back=review" if back == "review" else "")
            conn, db_error = connect()
            if not conn:
                flash(request, db_error, "error")
                return RedirectResponse(here, status_code=303)
            with conn:
                if not corrections.load(conn, kind, row_id):
                    raise HTTPException(404)
                try:
                    if action == "save":
                        result = corrections.save(conn, kind, row_id, form, date.today())
                    elif action == "category" and kind == "expense":
                        result = corrections.set_category(conn, row_id, form.get("category"))
                    elif action == "checked":
                        result = corrections.mark_checked(conn, kind, row_id, date.today())
                    elif action in ("remove", "restore"):
                        result = corrections.set_removed(conn, kind, row_id, action == "remove")
                    else:
                        raise ValueError("unknown action")
                except ValueError as exc:
                    flash(request, f"Not saved: {exc}", "error")
                    return RedirectResponse(here, status_code=303)
                conn.commit()
                row = corrections.load(conn, kind, row_id)
            flash(request, result)
            return RedirectResponse(back_url(row, back), status_code=303)

    for kind, base in SECTIONS.items():
        row_routes(kind, base)
