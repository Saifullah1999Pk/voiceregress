"""The numbers in a spoken line, written as digits or as English words.

It leans towards reading more numbers rather than fewer: a number it misses becomes a false alarm.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = (
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
)  # fmt: skip
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_WORDS = (
    {w: i for i, w in enumerate(_ONES)}
    | {w: i + 10 for i, w in enumerate(_TEENS)}
    | {w: (i + 2) * 10 for i, w in enumerate(_TENS)}
)
_SCALES = {"hundred": 100, "thousand": 1000}
_TOKEN = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|[a-z]+")
_HALF_HOUR = re.compile(r"\bhalf (?:an? )?hour")
_HOURS = re.compile(
    r"\b(?P<hours>\d+(?:\.\d+)?|an?) (?P<half>and a half )?hours?\b(?P<half_after> and a half)?"
    r"(?: (?:and )?(?P<minutes>\d+) min)?"
)


def said_numbers(text: str, unit: Literal["minutes"] | None = None) -> set[Decimal]:
    """Every number in ``text``. With ``unit="minutes"``, "half an hour" and "2 hours" also count, in minutes."""
    digits, numbers = _as_digits(text)
    if unit == "minutes":
        numbers |= _minutes(digits)
    return numbers


def _minutes(digits: str) -> set[Decimal]:
    found = {Decimal(30)} if _HALF_HOUR.search(digits) else set()
    for m in _HOURS.finditer(digits):
        hours = Decimal(m["hours"]) if m["hours"][0].isdigit() else Decimal(1)
        extra = 30 if m["half"] or m["half_after"] else int(m["minutes"] or 0)
        found.add(hours * 60 + extra)
    return found


class _Number:
    """One number being put together from words, e.g. "one thousand seven hundred and fifty"."""

    def __init__(self, value: Decimal, spelled: bool) -> None:
        self.thousands, self.rest, self.spelled = Decimal(0), value, spelled

    @property
    def value(self) -> Decimal:
        return self.thousands + self.rest

    def scale(self, by: int) -> None:
        if by == 1000:
            self.thousands, self.rest = (self.rest or 1) * Decimal(1000), Decimal(0)
        else:
            self.rest *= by

    def takes(self, value: int) -> bool:
        """Whether a following word belongs to this number: "forty" takes "five", "fourteen" does not take "fifty"."""
        if not self.spelled and not self.thousands and self.rest < 100:
            return False
        last_two = self.rest % 100
        return (last_two == 0 and self.value > 0) or (value < 10 and last_two >= 20 and last_two % 10 == 0)


def _as_digits(text: str) -> tuple[str, set[Decimal]]:
    """The text with its numbers as digits, and those numbers."""
    tokens = _TOKEN.findall(text.lower())
    out: list[str] = []
    found: set[Decimal] = set()
    current: _Number | None = None
    before: _Number | None = None  # the number just finished, when nothing stood between

    def finish() -> None:
        nonlocal current, before
        if current is None:
            before = None
            return
        out.append(str(current.value))
        found.add(current.value)
        if before and before.spelled and current.spelled and 10 <= before.value < 100 and 10 <= current.value < 100:
            found.add(before.value * 100 + current.value)  # a price said in two halves: "fourteen fifty"
        before, current = current, None

    for i, token in enumerate(tokens):
        if token[0].isdigit():
            finish()
            current = _Number(Decimal(token.replace(",", "")), spelled=False)
        elif token in _WORDS:
            if current is not None and current.takes(_WORDS[token]):
                current.rest += _WORDS[token]
            else:
                finish()
                current = _Number(Decimal(_WORDS[token]), spelled=True)
        elif token in _SCALES:
            if current is None:
                current = _Number(Decimal(1), spelled=True)
            current.scale(_SCALES[token])
        elif token == "and" and current is not None and _joins(current, tokens[i + 1 : i + 2]):
            continue
        else:
            finish()
            before = None
            out.append(token)
    finish()
    return " ".join(out), found


def _joins(current: _Number, following: list[str]) -> bool:
    """ "seven hundred and fifty" is one number; "forty and fifty" is two."""
    return bool(following) and following[0] in _WORDS and current.value >= 100 and current.rest % 100 == 0
