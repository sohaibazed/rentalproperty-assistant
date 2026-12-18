"""Reading a file's text on this machine (local_text.py): text layers, form fields, OCR."""

import os
from importlib.util import find_spec
from pathlib import Path

import pytest
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from rental_agent import local_text, pii

# RapidOCR's models are in the Docker image. On a Mac it fetches them the first time OCR runs;
# a test must not start that download. find_spec: look for them without loading RapidOCR.
HAS_OCR_MODELS = any((Path(find_spec("rapidocr").origin).parent / "models").glob("*.onnx"))
needs_ocr = pytest.mark.skipif(not HAS_OCR_MODELS, reason="the OCR models are not downloaded")


def _typed_pdf(path, pages: list[list[str]]):
    doc = FPDF(format="letter")
    doc.set_font("Helvetica", size=10)
    for lines in pages:
        doc.add_page()
        for line in lines:
            doc.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    doc.output(str(path))
    return path


def _picture(lines: list[str]) -> Image.Image:
    image = Image.new("RGB", (1000, 80 + 60 * len(lines)), "white")
    draw = ImageDraw.Draw(image)
    for n, line in enumerate(lines):
        draw.text((30, 30 + 60 * n), line, fill="black", font=ImageFont.load_default(size=30))
    return image


BODY = [f"Paragraph {n}: the tenant pays rent on the first day of each month." for n in range(8)]


def test_onnx_runtime_telemetry_is_off():
    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"        # set when local_text is loaded


def test_typed_pdf_keeps_lines_and_page_markers(tmp_path):
    path = _typed_pdf(tmp_path / "lease.pdf", [["Lease for 12 Oak St", *BODY],
                                               ["Monthly rent: $2,600.00", *BODY]])
    text = local_text.read(path)
    assert text.startswith("[page 1]\nLease for 12 Oak St\nParagraph 0:")
    assert "\n\n[page 2]\nMonthly rent: $2,600.00\n" in text
    assert local_text.pdf_text(path) == (text, 2)


def test_values_typed_into_a_fillable_form_are_read(tmp_path):
    # As on a W-9: the SSN is typed into three boxes, the EIN into two.
    typed = {"f1_01": "Jordan Sample", "f1_11": "536", "f1_12": "90", "f1_13": "4399",
             "f1_14": "39", "f1_15": "1234567"}
    writer = PdfWriter(clone_from=_typed_pdf(tmp_path / "blank.pdf", [["Form W-9", *BODY]]))
    refs = ArrayObject(writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject(name),
        NameObject("/V"): TextStringObject(value), NameObject("/F"): NumberObject(4),
        NameObject("/Rect"): ArrayObject(FloatObject(v) for v in (100, 600, 300, 620))}))
        for name, value in typed.items())
    writer.pages[0][NameObject("/Annots")] = refs
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): refs})
    path = tmp_path / "w9.pdf"
    writer.write(path)

    assert local_text.read(path).endswith(
        "[form fields]\nf1_01: Jordan Sample\nf1_11: 536-90-4399\nf1_14: 39\nf1_15: 1234567")
    sent = pii.masked_file(path)
    assert sent.endswith("[form fields]\nf1_01: Jordan Sample\nf1_11: [SSN]\nf1_14: 39\nf1_15: 1234567")
    assert "4399" not in sent


@pytest.mark.parametrize("name,data,why", [
    ("broken.pdf", b"%PDF-1.4 not a real PDF", "could not be opened"),
    ("broken.png", b"\x89PNG not a real picture", "could not be opened"),
    ("empty.txt", b"  \n", "no text could be read"),
    ("notes.docx", b"PK", "are not read"),
])
def test_what_cannot_be_read(tmp_path, name, data, why):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(local_text.Unreadable, match=why):
        local_text.read(path)


def test_too_many_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(local_text, "MAX_PAGES", 1)
    with pytest.raises(local_text.Unreadable, match="2 pages"):
        local_text.read(_typed_pdf(tmp_path / "long.pdf", [BODY, BODY]))


def test_ocr_runs_of_one_row_share_a_line():
    def box(left, top, right, bottom):
        return [(left, top), (right, top), (right, bottom), (left, bottom)]

    text = local_text._rows(
        [box(400, 12, 600, 40), box(10, 60, 200, 90), box(10, 10, 300, 40), box(400, 62, 500, 88)],
        ["000123456789", "TOTAL", "Account number", "54.20"])
    assert text == "Account number   000123456789\nTOTAL   54.20"


@needs_ocr
def test_a_picture_is_read_by_ocr_and_masked(tmp_path):
    path = tmp_path / "receipt.png"
    _picture(["HOME DEPOT", "TOTAL 54.20", "Account number 000123456789"]).save(path)
    assert "54.20" in local_text.read(path)
    sent = pii.masked_file(path)
    assert "000123456789" not in sent and "[ACCOUNT ending 6789]" in sent and "54.20" in sent


@needs_ocr
def test_a_scanned_page_is_read_by_ocr(tmp_path):
    # Page 1 is typed; page 2 is a picture with no text layer, as a scanner makes it.
    typed = _typed_pdf(tmp_path / "typed.pdf", [["Lease for 12 Oak St", *BODY]])
    scan = tmp_path / "scan.pdf"
    _picture(["Signed by Jordan Sample", "SSN 536-90-4399", "Rent 2600.00"]).save(scan)
    writer = PdfWriter(clone_from=typed)
    writer.append(scan)
    path = tmp_path / "signed-lease.pdf"
    writer.write(path)

    assert local_text.pdf_text(path)[0].endswith("[page 2]\n")       # no text layer there
    sent = pii.masked_file(path)
    assert "[page 1]\nLease for 12 Oak St" in sent                    # typed text is kept exact
    assert "2600.00" in sent and "536-90-4399" not in sent and "[SSN]" in sent


@needs_ocr
def test_a_picture_with_no_text_is_not_sent(tmp_path):
    path = tmp_path / "blank.png"
    Image.new("RGB", (300, 300), "white").save(path)
    with pytest.raises(local_text.Unreadable, match="no text could be read"):
        local_text.read(path)
