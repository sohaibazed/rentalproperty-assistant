"""Human approval of staged email transactions. No model calls are made here."""

from datetime import date
from decimal import Decimal, InvalidOperation

from rental_agent import categories, corrections, db


class MissingProposal(ValueError):
    """The pending message is missing, inaccessible, or already resolved."""


def resolve(conn, message_id: str, action: str, form: dict, reviewer: str,
            today: date) -> None:
    # RLS restricts the row to this account. Lock it until the ledger insert
    # and status change commit together, preventing double approval.
    proposal = db.lock_pending_email(conn, message_id)
    if proposal is None:
        raise MissingProposal("No pending email with that ID.")
    if action == "reject":
        db.resolve_pending_email(conn, message_id, "rejected", reviewer)
        return
    if action != "approve":
        raise ValueError("Unknown review action.")
    kind = proposal["kind"]
    if kind not in ("rent", "expense", "mortgage"):
        raise ValueError("Invalid proposed transaction type.")
    try:
        if not Decimal(str(form.get("amount"))).is_finite():
            raise ValueError("Amount must be finite.")
    except InvalidOperation:
        raise ValueError("Invalid amount.") from None
    # The type, receipt and source ID are never taken from the form. All editable
    # values are validated again against the current account's properties.
    data = corrections.validate(kind, form, {p["id"] for p in db.properties_list(conn)},
                                categories.load(conn), today)
    on, amount = date.fromisoformat(data["date"]), Decimal(data["amount"])
    property_id = data["property_id"]
    if kind in ("rent", "mortgage") and property_id is None:
        raise ValueError("Choose the property before approving.")
    if kind == "rent":
        lease_id = db.active_lease_id(conn, property_id, on)
        if lease_id is None:
            raise ValueError("No active lease for this property and date.")
        saved = db.insert_rent_payment(conn, lease_id=lease_id, amount=amount,
                                      paid_on=on, payer=data["payer"], message_id=message_id,
                                      needs_review=False)
    elif kind == "mortgage":
        saved = db.insert_mortgage_payment(conn, property_id=property_id, amount=amount,
                                          paid_on=on, lender=data["lender"], message_id=message_id,
                                          needs_review=False)
    else:
        saved = db.insert_expense(conn, property_id=property_id, amount=amount, spent_on=on,
                                  vendor=data["vendor"], description=data["description"],
                                  category=data["category"], receipt_path=proposal["receipt_path"],
                                  message_id=message_id, needs_review=False)
    if not saved:
        raise ValueError("A ledger entry already exists for this message.")
    db.resolve_pending_email(conn, message_id, kind, reviewer)
