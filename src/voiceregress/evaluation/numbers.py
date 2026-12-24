"""The numbers in a spoken line, written as digits or as English words.

It leans towards reading more numbers rather than fewer: a number it misses becomes a false alarm. Where a line can be
read two ways ("one thousand, seven hundred"), both readings count.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_WORDS = (
    {w: i for i, w in enumerate(_ONES)}
    | {w: i + 10 for i, w in enumerate(_TEENS)}
    | {w: (i + 2) * 10 for i, w in enumerate(_TENS)}
)
_SCALES = {"hundred": 100, "thousand": 1000, "k": 1000, "lakh": 100_000, "lakhs": 100_000}
_DIGITS = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,2}(?:,\d{2})*,\d{3}|\d+(?:\.\d+)?"  # 1,750 and 1,50,000
_TOKEN = re.compile(rf"{_DIGITS}|[a-z]+|[.!?;:,]")
_STOPS = set(".!?;:")

_HOUR = r"(?:hours?|hrs?)\b"
_PARTS = (
    (re.compile(rf"\bthree quarters? (?:of )?(?:an? )?{_HOUR}|\b3 quarters? (?:of )?(?:an? )?{_HOUR}"), 45),
    (re.compile(rf"(?<!and a )\bhalf (?:an? )?{_HOUR}"), 30),
    (re.compile(rf"(?<!and a )\bquarter (?:of )?(?:an? )?{_HOUR}"), 15),
)
_HOURS = re.compile(
    rf"\b(?P<hours>\d+(?:\.\d+)?|an?) (?:and a (?P<before>half|quarter) )?{_HOUR}"
    r"(?: and a (?P<after>half|quarter)\b)?(?: (?:and )?(?P<minutes>[1-5]?\d)\b(?!\.))?"
)
_EXTRA = {"half": 30, "quarter": 15}


def said_numbers(text: str, unit: Literal["minutes"] | None = None) -> set[Decimal]:
    """Every number in ``text``. With ``unit="minutes"``, "half an hour" and "2 hours" also count, in minutes."""
    tokens = _TOKEN.findall(text.lower().replace("-", " "))
    found: set[Decimal] = set()
    for reading in (tokens, [t for t in tokens if t != ","]):
        digits, numbers = _as_digits(reading)
        found |= numbers
        if unit == "minutes":
            found |= _minutes(digits)
    return found


def _minutes(digits: str) -> set[Decimal]:
    found: set[Decimal] = set()
    for pattern, minutes in _PARTS:
        digits, count = pattern.subn("|", digits)  # taken out, so that "half an hour" is not also "an hour"
        if count:
            found.add(Decimal(minutes))
    for m in _HOURS.finditer(digits):
        hours = Decimal(m["hours"]) if m["hours"][0].isdigit() else Decimal(1)
        part = m["before"] or m["after"]
        found.add(hours * 60)
        found.add(hours * 60 + (_EXTRA[part] if part else int(m["minutes"] or 0)))
    return found


class _Number:
    """One number being put together, e.g. "one thousand seven hundred and fifty" or "1 thousand 5 hundred"."""

    def __init__(self, value: Decimal, spelled: bool) -> None:
        self.large, self.rest, self.spelled, self.scaled = Decimal(0), value, spelled, False

    @property
    def value(self) -> Decimal:
        return self.large + self.rest

    def scale(self, by: int) -> None:
        self.scaled = True
        if by >= 1000:
            self.large, self.rest = self.large + (self.rest or Decimal(1)) * by, Decimal(0)
        else:
            self.rest = (self.rest or Decimal(1)) * by

    def takes(self, value: Decimal) -> bool:
        """Whether the next number belongs to this one: "forty" takes "five", "fourteen" does not take "fifty"."""
        if self.scaled:
            return value < (1000 if self.rest == 0 else 100 if self.rest % 100 == 0 else 0) or self._unit(value)
        return self.spelled and self._unit(value)

    def _unit(self, value: Decimal) -> bool:
        return 0 < value < 10 and self.rest % 100 >= 20 and self.rest % 10 == 0


def _as_digits(tokens: list[str]) -> tuple[str, set[Decimal]]:
    """The line with its numbers as digits, and those numbers."""
    out: list[str] = []
    found: set[Decimal] = set()
    current: _Number | None = None
    before: _Number | None = None  # the number just finished, when nothing stood between

    def finish() -> None:
        nonlocal current, before
        if current is not None:
            out.append(f"{current.value.normalize():f}")
            found.add(current.value)
            if before and before.spelled and current.spelled and 0 < before.value < 100 and 10 <= current.value < 100:
                found.add(before.value * 100 + current.value)  # an amount said in two halves: "fourteen fifty"
        before, current = current, None

    for i, token in enumerate(tokens):
        spelled = token in _WORDS
        if spelled or token[0].isdigit():
            value = Decimal(_WORDS[token]) if spelled else Decimal(token.replace(",", ""))
            if current is not None and current.takes(value):
                current.rest += value
            else:
                finish()
                current = _Number(value, spelled)
        elif token in _SCALES and (current is not None or token != "k"):
            if current is None:
                current = _Number(Decimal(1), spelled=True)
            current.scale(_SCALES[token])
        elif token == "and" and current is not None and _joins(current, tokens[i + 1 : i + 2]):
            continue
        else:
            finish()
            before = None
            out.append("|" if token in _STOPS or token == "," else token)
    finish()
    return " ".join(out), found


def _joins(current: _Number, following: list[str]) -> bool:
    """Whether "and" is inside a number: "seven hundred and fifty" is one number, "forty and fifty" is two."""
    if not following or not (following[0] in _WORDS or following[0].isdigit()):
        return False
    return current.scaled and current.rest % 100 == 0
