"""Leak test: made-up documents with known private numbers go through the same path as a chat
attachment (pii.masked_file). None of those numbers may be in the text that would be sent,
and the facts the imports need must still be there.

Every number here is invented.
"""

import re

import pytest
from fpdf import FPDF

from rental_agent import pii

SSN = "536-90-4399"
ACCOUNT = "000123456789"
LOAN = "0012345678"
ROUTING = "111000025"
CARD = "4111111111111111"
LICENSE = "12345678"
BIRTH = "01/05/1980"
PRIVATE = [SSN, ACCOUNT, LOAN, ROUTING, CARD, LICENSE]
EIN = "39-1234567"


def _leaked(sent: str) -> list[str]:
    """The private numbers still in `sent`, however their digits are spaced."""
    found = [number for number in PRIVATE
             if re.search("[ .-]?".join(re.sub(r"\D", "", number)), sent)]
    return found + ([BIRTH] if BIRTH in sent else [])


def _pdf(path, pages: list[list[tuple[str, str]]]):
    """A typed PDF. Each page is a list of rows; a row is a left and a right column."""
    doc = FPDF(format="letter")
    doc.set_font("Helvetica", size=10)
    for rows in pages:
        doc.add_page()
        for left, right in rows:
            doc.cell(100, 6, left)
            doc.cell(80, 6, right, new_x="LMARGIN", new_y="NEXT")
    doc.output(str(path))
    return path


FILLER = [(f"Instructions, line {n}: keep this copy with your tax records.", "")
          for n in range(12)]


def test_form_1099(tmp_path):
    sent = pii.masked_file(_pdf(tmp_path / "1099.pdf", [[
        ("PAYER'S name, street address, city", "1 Rents"),
        ("Maple Property Management LLC", "$30,000.00"),
        ("PAYER'S TIN", "RECIPIENT'S TIN"),
        (EIN, SSN),
        ("RECIPIENT'S name", "Account number (see instructions)"),
        ("Jordan Sample", ACCOUNT),
        ("Form 1099-MISC", "Calendar year 2026"), *FILLER],
        # Copy 2 prints the same numbers again, with no label beside them.
        [("Copy 2", "For recipient's state return"), (SSN.replace("-", ""), ACCOUNT), *FILLER]]))
    assert _leaked(sent) == []
    for kept in (EIN, "Jordan Sample", "$30,000.00", "Maple Property Management LLC",
                 "[ACCOUNT ending 6789]", "[page 2]"):
        assert kept in sent
    assert pii.summary(sent) == "2 SSNs, 2 account numbers"


def test_form_1098(tmp_path):
    sent = pii.masked_file(_pdf(tmp_path / "1098.pdf", [[
        ("RECIPIENT'S/LENDER'S name", "1 Mortgage interest received from payer(s)/borrower(s)"),
        ("First Example Bank", "$9,876.54"),
        ("RECIPIENT'S/LENDER'S TIN", "PAYER'S/BORROWER'S TIN"),
        (EIN, SSN),
        ("PAYER'S/BORROWER'S name", "2 Outstanding mortgage principal"),
        ("Jordan Sample", "$245,310.22"),
        ("Account number (see instructions)", "10 Other: property taxes paid"),
        (LOAN, "$5,432.10"),
        ("8 Address of property securing mortgage", "8705 Empire Blvd, Plano, TX 75024-1234"),
        *FILLER]]))
    assert _leaked(sent) == []
    for kept in (EIN, "$9,876.54", "$245,310.22", "$5,432.10", "75024-1234",
                 "[ACCOUNT ending 5678]"):
        assert kept in sent


def test_form_ss4_and_rental_application(tmp_path):
    sent = pii.masked_file(_pdf(tmp_path / "ss4.pdf", [[
        ("1 Legal name of entity", "8705empireblvdplanotx LLC"),
        ("7a Name of responsible party", "7b SSN, ITIN, or EIN"),
        ("Jordan Sample", SSN),
        ("EIN assigned", EIN),
        ("Applicant: Jordan Sample", f"Date of Birth: {BIRTH}"),
        (f"Driver's License No.: {LICENSE}", "State: TX"),
        (f"Checking account # {ACCOUNT}", f"Routing {ROUTING}"),
        (f"Card on file: {CARD}", "Monthly income $6,500.00"),
        *FILLER]]))
    assert _leaked(sent) == []
    for kept in (EIN, "8705empireblvdplanotx LLC", "$6,500.00", "[DATE OF BIRTH]",
                 "[ID NUMBER]", "[ROUTING NUMBER]", "[CARD ending 1111]"):
        assert kept in sent


def test_bank_statement(tmp_path):
    rows = [("01/05 Zelle from Jordan Sample", "2,500.00"), ("01/09 Check 1001", "1,250.00"),
            (f"01/15 ACH MORTGAGE CO LOAN {LOAN}", "1,843.22")]
    sent = pii.masked_file(_pdf(tmp_path / "statement.pdf", [
        [("First Example Bank", "Statement period 01/01/2026 to 01/31/2026"),
         (f"Account Number: {ACCOUNT}", f"Routing Number: {ROUTING}"), *rows, *FILLER],
        [("Page 2 of 2", ACCOUNT), *rows, *FILLER]]))
    assert _leaked(sent) == []
    assert sent.count("2,500.00") == 2 and sent.count("1,843.22") == 2
    assert "01/31/2026" in sent and "Check 1001" in sent


def test_bank_exports(tmp_path):
    ofx = tmp_path / "export.ofx"
    ofx.write_text(f"<OFX><BANKACCTFROM>\n<BANKID>{ROUTING}\n<ACCTID>{ACCOUNT}\n"
                   "<ACCTTYPE>CHECKING\n</BANKACCTFROM>\n<BANKTRANLIST>\n<DTSTART>20260101\n"
                   "<STMTTRN>\n<TRNTYPE>CREDIT\n<DTPOSTED>20260105120000\n<TRNAMT>2500.00\n"
                   "<FITID>202601050001\n<NAME>ZELLE FROM JORDAN SAMPLE\n</STMTTRN>\n</OFX>\n")
    sent = pii.masked_file(ofx)
    assert _leaked(sent) == []
    for kept in ("<DTSTART>20260101", "<DTPOSTED>20260105120000", "<TRNAMT>2500.00",
                 "<FITID>202601050001", "ZELLE FROM JORDAN SAMPLE"):
        assert kept in sent

    csv = tmp_path / "export.csv"
    csv.write_text("Account Number,Date,Description,Amount\n"
                   + "".join(f"{ACCOUNT},01/{day:02}/2026,ZELLE FROM JORDAN SAMPLE,2500.00\n"
                             for day in range(1, 29)))
    sent = pii.masked_file(csv)
    assert _leaked(sent) == []          # the heading is 27 rows above the last number
    assert sent.count("[ACCOUNT ending 6789]") == 28 and sent.count("2500.00") == 28


@pytest.mark.parametrize("typed", [
    f"The tenant's social is {SSN.replace('-', ' ')}, please add it",
    f"SSN {SSN.replace('-', '')}",
    f"his checking account number is {ACCOUNT} and routing number is {ROUTING}",
])
def test_what_the_owner_types(typed):
    assert _leaked(pii.mask(typed)) == []
