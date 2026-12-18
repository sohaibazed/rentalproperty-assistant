"""Masking private numbers (pii.py): what must be replaced and what must be kept."""

from datetime import UTC, datetime

import pytest

from rental_agent import chat, local_text, pii
from rental_agent.extract import _format_email
from rental_agent.gmail import EmailMessage


@pytest.mark.parametrize("text,masked", [
    # Social Security and taxpayer numbers
    ("Recipient's SSN: 536-90-4399", "Recipient's SSN: [SSN]"),
    ("SSN 536 90 4399 on file", "SSN [SSN] on file"),
    ("social security number 536904399", "social security number [SSN]"),
    ("SSN of the responsible party is 536904399", "SSN of the responsible party is [SSN]"),
    ("Sample 123-45-6789 with no label", "Sample [SSN] with no label"),
    ("ITIN 912-70-1234", "ITIN [SSN]"),
    ("Taxpayer Identification Number: 536904399", "Taxpayer Identification Number: [SSN]"),
    ("RECIPIENT'S TIN\n536904399", "RECIPIENT'S TIN\n[SSN]"),
    # Account, loan and card numbers keep their last four digits
    ("Account number: 000123456789", "Account number: [ACCOUNT ending 6789]"),
    ("Acct. No. 0001 2345 6789", "Acct. No. [ACCOUNT ending 6789]"),
    ("Account number000123456789", "Account number[ACCOUNT ending 6789]"),       # OCR lost a space
    ("Account number (see instructions) 000123456789",
     "Account number (see instructions) [ACCOUNT ending 6789]"),
    ("Checking account 000123456789", "Checking account [ACCOUNT ending 6789]"),
    ("Loan # 0012345678", "Loan # [ACCOUNT ending 5678]"),
    ("<ACCTID>000123456789", "<ACCTID>[ACCOUNT ending 6789]"),
    ("Card number 4111 1111 1111 1111", "Card number [CARD ending 1111]"),
    ("Paid with 4111111111111111 today", "Paid with [CARD ending 1111] today"),  # Luhn, no label
    # A label on the line above, as a form prints it
    ("Account Number   Statement Date\n000123456789   01/31/2026",
     "Account Number   Statement Date\n[ACCOUNT ending 6789]   01/31/2026"),
    ("PAYER'S TIN   RECIPIENT'S TIN\n12-3456789   536904399",
     "PAYER'S TIN   RECIPIENT'S TIN\n12-3456789   [SSN]"),
    # Routing numbers, IDs and dates of birth
    ("Routing number 111000025", "Routing number [ROUTING NUMBER]"),
    ("ABA/Routing: 111000025", "ABA/Routing: [ROUTING NUMBER]"),
    ("<BANKID>111000025", "<BANKID>[ROUTING NUMBER]"),
    ("Driver's License: 12345678", "Driver's License: [ID NUMBER]"),
    ("TX DL# 12345678", "TX DL# [ID NUMBER]"),
    ("Passport No. 123456789", "Passport No. [ID NUMBER]"),
    ("Date of Birth: 01/05/1980", "Date of Birth: [DATE OF BIRTH]"),
    ("DOB 1980-01-05", "DOB [DATE OF BIRTH]"),
    ("Born on January 5, 1980", "Born on [DATE OF BIRTH]"),
    # As the owner types it in the chat
    ("the account number is 000123456789", "the account number is [ACCOUNT ending 6789]"),
    ("his routing number is 111000025", "his routing number is [ROUTING NUMBER]"),
    # A column of a CSV file
    ("Date,Account Number,Amount\n01/05/2026,000123456789,2500.00",
     "Date,Account Number,Amount\n01/05/2026,[ACCOUNT ending 6789],2500.00"),
    ("Name,SSN\nJordan Sample,536904399", "Name,SSN\nJordan Sample,[SSN]"),
    # A label with its number beside it does not mask the numbers below it
    ("Routing number 111000025\nfile 806258073", "Routing number [ROUTING NUMBER]\nfile 806258073"),
    # Two labels claim one number: the kind that hides all of it wins
    ("Account Number   Routing Number\n000123456789   111000025",
     "Account Number   Routing Number\n[ACCOUNT ending 6789]   [ROUTING NUMBER]"),
    ("ID card number 12345678", "ID card number [ID NUMBER]"),
])
def test_private_numbers_are_masked(text, masked):
    assert pii.mask(text) == masked


@pytest.mark.parametrize("text", [
    "EIN 39-1234567",
    "PAYER'S TIN 12-3456789",                                   # an EIN under a TIN label
    "Tax ID: 39-1234567",
    "Plano, TX 75024-1234",
    "Call 972-555-1234 or (972) 555-1234",
    "Total due $1,234.56 on 12/31/2026",
    "Rent 2500.00 paid 2026-11-05",
    "SSN: XXX-XX-4399",                                         # the issuer masked it already
    "Account ending in 6789",
    "Account balance: $245,310.22",
    "Loan amount 250000",
    "8705 Empire Blvd, file number 806258073",
    "Responsible party EIN 39-1234567, file 806258073",
    "Property ID 2634153",
    "<DTPOSTED>20260105120000",
    "<FITID>202601050001",
    "Invoice 100234 for $54.20",
    "Your account summary\nBeginning balance 1,200.00\nDeposits 2,500.00",
    "Lease signed on 01/05/2026 by Jordan Sample",
    "Account number (see instructions)\nFirst Example Bank\nPlano, TX 75024-1234",
    "RECIPIENT'S TIN   1 Rents\nXXX-XX-4399   500.00 2026",
    "My loan is 250000 at 6%",
    "Account Number,Date,Amount\nending 6789,01/05/2026,2500.00",
    "No numbers at all",
])
def test_what_the_imports_need_is_kept(text):
    assert pii.mask(text) == text


def test_a_number_found_once_is_masked_everywhere():
    text = ("Account number: 000123456789\n" + "01/05 Zelle from Jordan Sample 2,500.00\n" * 5
            + "Page 2 of 2   0001 2345 6789\nSSN 536-90-4399; later written 536904399")
    masked = pii.mask(text)
    assert "6789\n" not in masked.replace("ending 6789]\n", "")     # no bare copy is left
    assert masked.count("[ACCOUNT ending 6789]") == 2 and masked.count("[SSN]") == 2
    assert masked.count("2,500.00") == 5


def test_masking_twice_changes_nothing():
    text = ("Responsible party SSN 123-45-6789, EIN 39-1234567, file 806258073\n"
            "Account number 000123456789\nRouting number 111000025\nfile 806258073\n")
    once = pii.mask(text)
    assert once == ("Responsible party SSN [SSN], EIN 39-1234567, file 806258073\n"
                    "Account number [ACCOUNT ending 6789]\nRouting number [ROUTING NUMBER]\n"
                    "file 806258073\n")
    # A tag is not a label: "[ROUTING NUMBER]" must not mask the 9 digits on the next line.
    assert pii.mask(once) == once
    # A label does not reach past the tag of its own number to the next one.
    assert pii.mask("SSN: 536904399 806258073") == "SSN: [SSN] 806258073"
    assert pii.mask("SSN: [SSN] 806258073") == "SSN: [SSN] 806258073"


def test_summary_counts_the_tags():
    masked = pii.mask("SSN 536-90-4399 and 536-90-4400\nAccount number 000123456789\n"
                      "Date of Birth: 01/05/1980")
    assert pii.summary(masked) == "2 SSNs, 1 account number, 1 date of birth"
    assert pii.summary("Rent $2,500.00") == ""


def test_masked_file_keeps_a_copy_and_reuses_it(tmp_path, monkeypatch):
    note = tmp_path / "note.txt"
    note.write_text("Tenant SSN 536-90-4399")
    assert pii.masked_file(note) == "Tenant SSN [SSN]"
    copy = pii.masked_copy(note)
    assert copy.name == "note.txt.masked.txt" and copy.read_text() == "Tenant SSN [SSN]"
    monkeypatch.setattr(local_text, "read", lambda path: pytest.fail("read the file again"))
    assert pii.masked_file(note) == "Tenant SSN [SSN]"


def test_a_file_that_cannot_be_read_is_not_sent(tmp_path):
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.4 not a real PDF")
    with pytest.raises(local_text.Unreadable):
        pii.masked_file(bad)
    assert not pii.masked_copy(bad).exists()
    sent = chat.attachment_text(bad)
    assert sent.startswith("[Not sent.") and "could not be opened" in sent


def test_the_email_sent_for_extraction_is_masked():
    msg = EmailMessage("m1", "Bank <alerts@bank.example>", "Statement for account 000123456789",
                       datetime(2026, 11, 5, tzinfo=UTC), "Your SSN on file: 536-90-4399. Paid $54.20.",
                       pdf_text={"stmt.pdf": "Routing number 111000025\nAmount due 250.00"})
    sent = _format_email(msg)
    for private in ("000123456789", "536-90-4399", "111000025"):
        assert private not in sent
    assert "[ACCOUNT ending 6789]" in sent and "Paid $54.20" in sent and "Amount due 250.00" in sent


def test_what_the_chat_tools_return_is_masked():
    sent = chat._rows([{"id": 7, "amount": "1843.22", "description": "Loan # 0012345678 payment"}])
    assert sent["content"][0]["text"] == (
        '[{"id": 7, "amount": "1843.22", "description": "Loan # [ACCOUNT ending 5678] payment"}]')
