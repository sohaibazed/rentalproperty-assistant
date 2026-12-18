"""Replace private numbers in text before the text leaves this machine.

Masked: Social Security and taxpayer numbers, bank account, loan and card numbers (the last
four digits stay), routing numbers, driver's licence and passport numbers, and dates of birth.
Kept: names, addresses, EINs (12-3456789), phone numbers, amounts and other dates. The
imports need those.

Detection is Microsoft Presidio with rules only; no model decides anything, so the same text
always gives the same result:
- Presidio's recognizers for a number that proves itself: an SSN or ITIN in its usual shape,
  and a card number that passes the Luhn check;
- the rules in RULES for a number that only its label gives away ("Account number
  000123456789"). The label must be right before the number on the same line. A label with
  no number beside it names the numbers on the two lines below it, as a form prints them;
- a number found once is masked wherever else the text prints it.

Rules can miss a number that is split across lines, misread by OCR or spelled out in words.
"""

import logging
import re
import threading
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer,
    UsItinRecognizer,
    UsSsnRecognizer,
)

from rental_agent import local_text

# Presidio logs several INFO lines for every text it checks.
logging.getLogger("presidio-analyzer").setLevel(logging.WARNING)

SSN, ACCOUNT, CARD, ROUTING, ID, BIRTH = (
    "SSN", "ACCOUNT", "CARD", "ROUTING NUMBER", "ID NUMBER", "DATE OF BIRTH")
# Tag -> (one, several), in the order the chat lists them.
NAMES = {SSN: ("SSN", "SSNs"), ACCOUNT: ("account number", "account numbers"),
         CARD: ("card number", "card numbers"), ROUTING: ("routing number", "routing numbers"),
         ID: ("ID number", "ID numbers"), BIRTH: ("date of birth", "dates of birth")}
KEEPS_LAST_FOUR = {ACCOUNT, CARD}       # "[ACCOUNT ending 6789]": enough to tell accounts apart
PRESIDIO_KINDS = {"US_SSN": SSN, "US_ITIN": SSN, "CREDIT_CARD": CARD}
MASKED_SUFFIX = ".masked.txt"

# Presidio scores a number in its usual shape 0.5 or more, and a bare run of digits that only
# might be one 0.3 or less. A bare run is masked by its label (RULES), not by its shape.
THRESHOLD = 0.35
LABELLED = 0.8
LINES_BELOW = 2                         # how far under its label a form prints a value
MIN_DIGITS_TO_REPEAT = 6

# Not the tail of a longer number, an amount or a date. A comma may come before or after: in
# a CSV file it ends a field, and the three digits between the commas of 1,234,567 are too
# few to match any shape here.
_NOT_IN_NUMBER = r"(?<![\d$./-])"
# 536-90-4399, 536 90 4399, 536904399. Both separators are the same: 75024-1234 is a ZIP code
# and "500.00 2026" is an amount and a year.
_NINE = _NOT_IN_NUMBER + r"\d{3}(?P<sep>[- .]?)\d{2}(?P=sep)\d{4}(?![\d-])"
_LONG = _NOT_IN_NUMBER + r"\d(?:[ -]?\d){5,18}(?![\d/]|\.\d)"           # 6 to 19 digits
_ROUTING = _NOT_IN_NUMBER + r"\d{9}(?![\d-])"
_DATE = (r"(?<![\d/.-])(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}"
         r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[ \t]+\d{1,2},?[ \t]+\d{4})"
         r"(?![\d/-])")
_ID = _NOT_IN_NUMBER + r"(?:\b[a-z]{1,2})?\d{6,12}(?![\w/-]|\.\d)"       # 12345678, A1234567
# Shapes that a long run of digits and dashes can have and that are not account numbers.
_NOT_AN_ACCOUNT = re.compile(r"\d{2}-\d{7}|\d{4}-\d{2}-\d{2}|\d{1,2}-\d{1,2}-\d{4}")
# Under a label, 75024-1234 is the ZIP code of an address. Right after one ("Account number
# 75024-1234") it is masked.
_ZIP = re.compile(r"\d{5}-\d{4}")
_TAG = r"\[(?P<kind>" + "|".join(NAMES) + r")(?: ending \d{1,4})?\]"

_NUMBER_WORD = r"(?:number|num|nbr|no|id|#|ending(?:[ \t]+in)?)"
# After a label: "Account number: 123", "Acct. No. 123", "<ACCTID>123", "Account number
# (see instructions) 123". OCR can drop the space, so nothing at all is fine too.
_GAP = r"[ \t:#.>=-]*(?:\([^)\n]{0,40}\)[ \t:#.>=-]*)?"
# After an SSN label, words may come first: "SSN of the responsible party is 536904399".
_WORDS = r"[^\d\n]{0,40}?"


@dataclass(frozen=True)
class Rule:
    kind: str
    label: str              # the words that name the number
    value: str              # the number's shape
    gap: str = _GAP
    # A label such as "account" is also an everyday word. On a line above the number it
    # counts only with "number", "no." or "#" after it.
    needs_number_word_above: bool = True


RULES = [
    Rule(SSN, r"ssn|ss[ \t]?#|social[ \t]+security|itin|tin"
              r"|tax(?:payer)?[ \t]+id(?:entification)?", _NINE, gap=_WORDS,
         needs_number_word_above=False),
    Rule(ACCOUNT, r"acc(?:oun)?t|a/c|loan", _LONG),
    Rule(CARD, r"card", _LONG),
    Rule(ROUTING, r"routing(?:[ \t]+transit)?|aba|rtn|bankid", _ROUTING,
         needs_number_word_above=False),
    Rule(ID, r"driver['’]?s?[ \t]+licen[cs]e|drivers?[ \t]+lic|dl|tdl|licen[cs]e|passport"
             r"|state[ \t]+id|id[ \t]+card", _ID),
    Rule(BIRTH, r"d\.?o\.?b|date[ \t]+of[ \t]+birth|birth[ \t]*date|birthday"
                r"|born(?:[ \t]+on)?", _DATE, gap=_WORDS, needs_number_word_above=False),
]


def _label(rule: Rule, *, number_word: str) -> str:
    # "[" before the label: it is one of this module's own tags, such as "[SSN]", not a label.
    # "is" after the number word, as the owner types it: "the account number is 000123456789".
    return (rf"(?<![a-z\[])(?:{rule.label})"
            rf"(?:[ \t.]*{_NUMBER_WORD}\.?(?:[ \t]+(?:is|was))?){number_word}\.?(?![a-z])")


# For each rule: the label with its number beside it, the label alone, the number alone.
# Beside a label, a tag counts as its number: that number is masked already, and the label
# must not reach past the tag to the next number. So masking twice changes nothing.
_PATTERNS = [(rule,
              re.compile(_label(rule, number_word="?") + rule.gap
                         + rf"(?:(?P<value>{rule.value})|{_TAG})", re.IGNORECASE),
              re.compile(_label(rule, number_word="" if rule.needs_number_word_above else "?"),
                         re.IGNORECASE),
              re.compile(rule.value, re.IGNORECASE)) for rule in RULES]


def _plausible(kind: str, value: str) -> bool:
    return kind not in KEEPS_LAST_FOUR or not _NOT_AN_ACCOUNT.fullmatch(value)


def _inside(matches: list[re.Match], starts: list[int], at: int) -> bool:
    """Is position `at` inside one of `matches`? They are in order and do not overlap."""
    index = bisect_right(starts, at) - 1
    return index >= 0 and at < matches[index].end()


def labelled(text: str) -> list[tuple[str, int, int]]:
    """(kind, start, end) of each number that its label gives away."""
    lines = [(m.start(), m.group()) for m in re.finditer(r"[^\n]+", text) if m.group().strip()]
    found = []
    for rule, beside, label, value in _PATTERNS:
        matches = list(beside.finditer(text))
        starts = [m.start() for m in matches]
        found += [(rule.kind, m.start("value"), m.end("value")) for m in matches if m["value"]]
        for index, (at, line) in enumerate(lines):
            # A label with its number beside it does not also name the numbers below it.
            if all(_inside(matches, starts, at + m.start()) for m in label.finditer(line)):
                continue
            for start, below in lines[index + 1:index + 1 + LINES_BELOW]:
                found += [(rule.kind, start + m.start(), start + m.end())
                          for m in value.finditer(below) if not _ZIP.fullmatch(m.group())]
    return [(kind, start, end) for kind, start, end in found
            if _plausible(kind, text[start:end])]


class LabelledNumbers(EntityRecognizer):
    """RULES, as a Presidio recognizer."""

    def __init__(self) -> None:
        super().__init__(supported_entities=[rule.kind for rule in RULES], name="LabelledNumbers")

    def load(self) -> None:
        pass

    def analyze(self, text: str, entities: list[str], nlp_artifacts=None) -> list[RecognizerResult]:
        return [RecognizerResult(kind, start, end, LABELLED)
                for kind, start, end in labelled(text) if kind in entities]


_lock = threading.Lock()
_analyzer: AnalyzerEngine | None = None


def _engine() -> AnalyzerEngine:
    global _analyzer
    with _lock:
        if _analyzer is None:
            registry = RecognizerRegistry(supported_languages=["en"])
            for recognizer in (
                UsSsnRecognizer(), UsItinRecognizer(), CreditCardRecognizer(),
                # Presidio skips well-known sample SSNs such as 123-45-6789. A number written
                # with both dashes is masked whatever its digits are.
                PatternRecognizer(supported_entity=SSN, name="DashedSsn", patterns=[
                    Pattern("dashed", r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])", LABELLED)]),
                LabelledNumbers(),
            ):
                registry.add_recognizer(recognizer)
            # No language model: these rules need no word analysis, and Presidio's own
            # nearby-word boost is left out so that a result never depends on tokenizing.
            _analyzer = AnalyzerEngine(registry=registry, supported_languages=["en"],
                                       nlp_engine=NoOpNlpEngine(
                                           [{"lang_code": "en", "model_name": ""}]))
        return _analyzer


def _repeats(text: str, spans: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    """A number found once is private wherever else the text prints it: on a later page, or
    in a table row far from the column's heading."""
    kinds: dict[str, str] = {}
    for kind, start, end in spans:
        digits = re.sub(r"\D", "", text[start:end])
        if kind != BIRTH and len(digits) >= MIN_DIGITS_TO_REPEAT:
            kinds.setdefault(digits, kind)
    if not kinds:
        return []
    numbers = "|".join("[ .-]?".join(digits) for digits in sorted(kinds, key=len, reverse=True))
    pattern = re.compile(rf"(?<![\d$])(?:{numbers})(?!\d|\.\d)")
    return [(kinds[re.sub(r"\D", "", m.group())], m.start(), m.end())
            for m in pattern.finditer(text)]


def _longest(spans: list[tuple[str, int, int]], length: int) -> list[tuple[str, int, int]]:
    """Where spans overlap, the longest one wins. When two kinds claim the same number, the
    kind that hides all of it wins; then the order of NAMES decides, so that the result never
    depends on the order of `spans`."""
    order = list(NAMES)
    taken = bytearray(length)
    kept = []
    for kind, start, end in sorted(set(spans), key=lambda span: (
            span[1] - span[2], span[0] in KEEPS_LAST_FOUR, order.index(span[0]), span[1])):
        if not any(taken[start:end]):
            taken[start:end] = b"\x01" * (end - start)
            kept.append((kind, start, end))
    return sorted(kept, key=lambda span: span[1])


def _tag(kind: str, value: str) -> str:
    if kind in KEEPS_LAST_FOUR:
        digits = re.sub(r"\D", "", value)
        return f"[{kind} ending {digits[-4:]}]"
    return f"[{kind}]"


def mask(text: str) -> str:
    """`text` with each private number replaced by a tag such as [SSN] or
    [ACCOUNT ending 6789]. Masking text that is already masked changes nothing."""
    if not re.search(r"\d", text):
        return text                     # every kind of private number has a digit
    results = _engine().analyze(text=text, language="en", score_threshold=THRESHOLD)
    found = _longest([(PRESIDIO_KINDS.get(r.entity_type, r.entity_type), r.start, r.end)
                      for r in results], len(text))
    parts, last = [], 0
    for kind, start, end in _longest(found + _repeats(text, found), len(text)):
        parts += [text[last:start], _tag(kind, text[start:end])]
        last = end
    return "".join([*parts, text[last:]])


def summary(masked: str) -> str:
    """What was masked in a text, counted from its tags: "2 SSNs, 1 account number". Empty
    when nothing was."""
    counts = Counter(m["kind"] for m in re.finditer(_TAG, masked))
    return ", ".join(f"{counts[kind]} {NAMES[kind][counts[kind] > 1]}"
                     for kind in NAMES if counts[kind])


def masked_copy(path: Path) -> Path:
    return path.with_name(path.name + MASKED_SUFFIX)


def masked_file(path: Path) -> str:
    """The file's text, read on this machine (local_text.read) and masked. The masked text
    is kept beside the file as <name>.masked.txt: it is all of the file that Claude is sent,
    and the owner can open it to check. Raises local_text.Unreadable."""
    copy = masked_copy(path)
    if copy.exists() and copy.stat().st_mtime >= path.stat().st_mtime:
        return copy.read_text()
    text = mask(local_text.read(path))
    copy.write_text(text)
    return text
