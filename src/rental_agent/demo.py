"""Made-up data for a demo account: one LLC, one house, two tenants, a lease and its
extension, and the rent, mortgage payments, expenses and reminders since the lease began.

Dates are relative to the day it runs, so the dashboard looks current. It only adds rows,
through the current account's connection, and refuses an account that already has a property.
Every name, address and email is fictional.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import psycopg

LLC = "Bluebonnet Demo Holdings LLC"
TENANTS = [("Jordan Sample", "jordan.sample@example.com", "555-0142"),
           ("Riley Sample", "riley.sample@example.com", "555-0143")]
RENT = Decimal("2350.00")
RENT_AFTER_EXTENSION = Decimal("2425.00")
DEPOSIT = Decimal("2400.00")
MORTGAGE = Decimal("1684.22")
LEASE_MONTHS_AGO = 14        # the original lease began this many months back

# (months back, day, amount, vendor, description, Schedule E line)
EXPENSES = [
    (13, 5, "1420.00", "Lone Star Demo Insurance", "Landlord policy, yearly premium", "insurance"),
    (9, 12, "285.00", "Demo Air & Heat", "HVAC capacitor replaced", "repairs"),
    (8, 20, "450.00", "Example CPA Group", "Tax return preparation", "legal_professional"),
    (6, 3, "180.00", "Clear Gutter Co.", "Gutter cleaning", "cleaning_maintenance"),
    (4, 17, "340.00", "Demo Plumbing", "Garbage disposal replaced", "repairs"),
    (1, 1, "1420.00", "Lone Star Demo Insurance", "Landlord policy, yearly premium", "insurance"),
    (1, 22, "165.00", "Demo Plumbing", "Kitchen faucet leak fixed", "repairs"),
]
PROPERTY_TAX = Decimal("6850.00")    # paid each January 31


def _month(today: date, months_back: int, day: int = 1) -> date:
    """`day` of the month `months_back` months before today's month."""
    index = today.year * 12 + today.month - 1 - months_back
    return date(index // 12, index % 12 + 1, day)


def _years_later(day: date, years: int) -> date:
    return day.replace(year=day.year + years)


def seed(conn: psycopg.Connection, today: date) -> None:
    """Fill the connection's account with the demo data. The caller commits."""
    if conn.execute("select exists (select 1 from properties)").fetchone()[0]:
        raise ValueError("this account already has a property; the demo data is only "
                         "added to an empty account")

    def new(sql: str, *params) -> int:
        return conn.execute(sql + " returning id", params).fetchone()[0]

    llc = new("""insert into llcs (name, formed_on, management, members, managers,
                                   registered_agent, mailing_address)
                 values (%s, '2021-03-15', 'members', %s, '{}', 'Demo Registered Agents Inc.',
                         'PO Box 1000, Frisco, TX 75034')""",
              LLC, json.dumps([{"name": "Alex Demo", "percent": 100}]))
    prop = new("""insert into properties (address, city, county, zip, landlord_names,
                                          property_type, beds, baths, sqft, purchase_date,
                                          cost_basis, llc_id)
                  values ('4210 Example Oak Dr', 'Frisco', 'Collin', '75034', %s,
                          'single-family house', 3, 2, 1850, '2021-06-01', 310000, %s)""",
               [LLC], llc)
    tenants = [new("insert into tenants (full_name, email, phone) values (%s, %s, %s)", *t)
               for t in TENANTS]

    # The original 12-month lease, then a 12-month extension that is current today.
    start = _month(today, LEASE_MONTHS_AGO)
    extension_start = _years_later(start, 1)
    terms = [
        new("""insert into leases (property_id, start_date, end_date, monthly_rent, deposit)
               values (%s, %s, %s, %s, %s)""",
            prop, start, extension_start - timedelta(days=1), RENT, DEPOSIT),
        new("""insert into leases (property_id, start_date, end_date, monthly_rent, deposit,
                                   original_lease_date)
               values (%s, %s, %s, %s, %s, %s)""",
            prop, extension_start, _years_later(start, 2) - timedelta(days=1),
            RENT_AFTER_EXTENSION, DEPOSIT, start),
    ]
    for lease in terms:
        for tenant in tenants:
            conn.execute("insert into lease_tenants (lease_id, tenant_id) values (%s, %s)",
                         (lease, tenant))

    # Rent and the mortgage, paid on the 1st of every month since the lease began.
    for months_back in range(LEASE_MONTHS_AGO, -1, -1):
        first = _month(today, months_back)
        lease, rent = ((terms[0], RENT) if first < extension_start
                       else (terms[1], RENT_AFTER_EXTENSION))
        conn.execute("insert into rent_payments (lease_id, amount, paid_on, payer) "
                     "values (%s, %s, %s, %s)", (lease, rent, first, TENANTS[0][0]))
        conn.execute("insert into mortgage_payments (property_id, amount, paid_on, lender) "
                     "values (%s, %s, %s, 'Example Home Loans')", (prop, MORTGAGE, first))

    def expense(spent_on, amount, vendor, description, category, needs_review=False):
        conn.execute("""insert into expenses (property_id, amount, spent_on, vendor, description,
                                              schedule_e_category, needs_review)
                        values (%s, %s, %s, %s, %s, %s, %s)""",
                     (prop, amount, spent_on, vendor, description, category, needs_review))

    for months_back, day, amount, vendor, description, category in EXPENSES:
        expense(_month(today, months_back, day), Decimal(amount), vendor, description, category)
    for year in range(start.year, today.year + 1):
        due = date(year, 1, 31)
        if start <= due <= today:
            expense(due, PROPERTY_TAX, "Collin County Tax Office",
                    f"{year - 1} property tax", "taxes")
    # One to approve on the Review page, as if the email sync had found it.
    expense(_month(today, 0), Decimal("47.83"), "Demo Hardware",
            "Smoke detector batteries", "supplies", needs_review=True)

    reminders = [
        ("Insurance renewal", prop, _years_later(_month(today, 1, 1), 1), 12, 30,
         "Compare quotes before the policy renews."),
        ("Replace HVAC filter", prop, _month(today, -1), 3, 7, "20x25x1, MERV 8."),
        ("Texas franchise tax report", None,
         date(today.year + (today >= date(today.year, 5, 15)), 5, 15), 12, 45,
         "No tax due under the threshold; the report is still required."),
    ]
    for title, property_id, due_on, repeat, lead, note in reminders:
        conn.execute("""insert into reminders (title, property_id, due_on, repeat_months,
                                               lead_days, note)
                        values (%s, %s, %s, %s, %s, %s)""",
                     (title, property_id, due_on, repeat, lead, note))
