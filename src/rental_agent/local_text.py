"""Read a file's text on this machine. Nothing here uses the network.

pii.mask() runs on the text this module returns, and only that masked text is sent to Claude,
so a picture or a PDF never leaves the machine.

- A PDF page with a text layer is read from that layer: exact, no reading mistakes.
- A PDF page without one (a scan) and a picture are read by OCR: RapidOCR on the CPU. Its
  models are part of the Docker image (see the Dockerfile). Outside Docker, RapidOCR fetches
  them into its own package folder the first time it runs.
- TXT, CSV, MD, OFX and QFX files are read as they are.
"""

import os
import re
import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps
from pypdf import PageObject, PdfReader
from pypdf.errors import FileNotDecryptedError

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
TEXT_TYPES = {".txt", ".csv", ".md", ".ofx", ".qfx"}  # OFX/QFX: bank exports

# A PDF page whose text layer has fewer words than this is also read by OCR: it is a scan,
# or a scan under a line of typed text (an e-signature stamp, say).
MIN_WORDS_PER_PAGE = 30
MAX_PAGES = 100
OCR_DPI = 200           # sharp enough for small print on a statement
COLUMN_GAP = "   "      # between two runs of text on one line of a page

# ONNX Runtime, which runs the OCR models, sends usage events to Microsoft unless this is set
# before it starts (the Privacy.md in its package). The Dockerfile sets it too.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

# One at a time: PDFium is not thread-safe, and OCR uses every CPU core anyway.
_lock = threading.RLock()
_engine: Any = None


class Unreadable(Exception):
    """The file's text could not be read here. The message says why, for the owner."""


def read(path: Path) -> str:
    """The file's text. A PDF's pages are split by [page N] markers."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        text = _pdf(path)
    elif ext in IMAGE_TYPES:
        text = _picture(path)
    elif ext in TEXT_TYPES:
        text = path.read_text(errors="replace")
    else:
        raise Unreadable(f"{ext or 'this kind of'} files are not read")
    if not text.strip():
        raise Unreadable("no text could be read from it")
    return text


def pdf_text(path: Path) -> tuple[str, int]:
    """Text layer of a PDF with [page N] markers, and the page count. No OCR: a scanned
    page comes back empty."""
    pages = [_text_layer(page) for page in PdfReader(path).pages]
    return _with_markers(pages), len(pages)


def _with_markers(pages: list[str]) -> str:
    return "\n\n".join(f"[page {number}]\n{text}" for number, text in enumerate(pages, 1))


def _text_layer(page: PageObject) -> str:
    """The page's typed text, one line of the page per line, columns kept apart."""
    try:
        text = page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
    except Exception:  # noqa: BLE001 — layout mode fails on some fonts; plain mode still reads
        text = page.extract_text()
    lines = (re.sub(r" {3,}", COLUMN_GAP, line.strip()) for line in (text or "").splitlines())
    return "\n".join(line for line in lines if line)


def _form_fields(reader: PdfReader) -> str:
    """What was typed into a fillable form. Those values are not part of the page text."""
    lines = []
    for name, field in (reader.get_fields() or {}).items():
        value = field.get("/V")
        if isinstance(value, str) and value.strip() and value != "/Off":
            lines.append(f"{name.rsplit('.', 1)[-1]}: {value.strip()}")
    # A form such as the W-9 has three boxes for an SSN: 3, 2 and 4 digits. Put them on one
    # line as 536-90-4399, the shape that pii.mask() replaces.
    return re.sub(r"(?m)^(.*: \d{3})\n.*: (\d{2})\n.*: (\d{4})$", r"\1-\2-\3", "\n".join(lines))


def _pdf(path: Path) -> str:
    try:
        reader = PdfReader(path)
        count = len(reader.pages)
        if count > MAX_PAGES:
            raise Unreadable(f"it has {count} pages; the most is {MAX_PAGES}")
        pages = [_text_layer(page) for page in reader.pages]
        fields = _form_fields(reader)
    except Unreadable:
        raise
    except FileNotDecryptedError:
        raise Unreadable("it is protected by a password") from None
    except Exception as exc:  # a damaged PDF fails in many ways; none is sent
        raise Unreadable(f"the PDF could not be opened ({type(exc).__name__})") from exc

    thin = [i for i, text in enumerate(pages) if len(text.split()) < MIN_WORDS_PER_PAGE]
    if thin:
        for i, scanned in _scan_pages(path, thin).items():
            # A short typed page (a cover sheet) keeps its exact text; a scan has far more
            # words in the picture than in the text layer.
            if len(scanned.split()) > 2 * len(pages[i].split()):
                pages[i] = scanned
    text = _with_markers(pages)
    return f"{text}\n\n[form fields]\n{fields}" if fields else text


def _scan_pages(path: Path, indexes: list[int]) -> dict[int, str]:
    """OCR text of the given pages (numbered from 0)."""
    import pypdfium2

    with _lock:
        try:
            pdf = pypdfium2.PdfDocument(path)
        except Exception as exc:  # as in _pdf
            raise Unreadable(f"the PDF could not be drawn ({type(exc).__name__})") from exc
        try:
            # One page at a time: a page drawn at 200 dpi is about 11 MB in memory.
            return {i: _ocr(pdf[i].render(scale=OCR_DPI / 72).to_pil()) for i in indexes}
        finally:
            pdf.close()


def _picture(path: Path) -> str:
    try:
        with Image.open(path) as image:
            upright = ImageOps.exif_transpose(image)    # a phone photo taken sideways
            return _ocr(upright)
    except Unreadable:
        raise
    except Exception as exc:  # a damaged picture fails in many ways
        raise Unreadable(f"the picture could not be opened ({type(exc).__name__})") from exc


def _ocr(image: Image.Image) -> str:
    """The text in one picture."""
    global _engine
    with _lock:
        try:
            if _engine is None:
                import onnxruntime
                from rapidocr import RapidOCR

                onnxruntime.disable_telemetry_events()      # as well as ORT_DISABLE_TELEMETRY
                _engine = RapidOCR(params={"Global.log_level": "warning"})
            result = _engine(image.convert("RGB"))
        except Exception as exc:  # without OCR the file is not sent at all
            raise Unreadable(f"the scan reader failed ({type(exc).__name__}: {exc})") from exc
    if result.txts is None or result.boxes is None:
        return ""
    return _rows([[(float(x), float(y)) for x, y in box] for box in result.boxes],
                 list(result.txts))


def _rows(boxes: list[list[tuple[float, float]]], texts: list[str]) -> str:
    """OCR returns one box per run of text. Put the runs of one row on one line, left to
    right, so a label and the value beside it stay together."""
    runs = sorted((min(y for _, y in box), max(y for _, y in box), min(x for x, _ in box), text)
                  for box, text in zip(boxes, texts, strict=True))
    rows: list[tuple[float, float, list[tuple[float, str]]]] = []   # top, bottom, runs
    for top, bottom, left, text in runs:
        middle = (top + bottom) / 2
        if rows and rows[-1][0] <= middle <= rows[-1][1]:
            rows[-1][2].append((left, text))
        else:
            rows.append((top, bottom, [(left, text)]))
    return "\n".join(COLUMN_GAP.join(text for _, text in sorted(row)) for _, _, row in rows)
