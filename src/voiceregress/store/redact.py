"""Taking phone numbers, and whatever else a project names, out of a call before it is stored.

The same number always gets the same label, however it was written, so a test can still tell two numbers apart. Labels
use letters: a digit in one would look like a number the caller had said. Where a run of digits could be amounts or a
phone number, only shapes that phone numbers have are replaced.

Patterns alone cannot tell where one number ends and the next begins (Milestone 2). With the project's country
(``region``), a run of digit groups is cut between its written groups where the parts are valid numbers of that
country, or of any country when written with ``+`` or ``00`` (Google's numbering plans, ``phonenumbers``); without one,
only the latter. Digits no valid number covers are judged by the patterns, as before: a doubt is replaced.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from typing import Annotated, Any

import phonenumbers
from pydantic import AfterValidator, ConfigDict, Field

from voiceregress.schema.base import Model, Pattern, parse
from voiceregress.schema.calls import CallRecord

_WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_WORDS |= {"six": "6", "seven": "7", "eight": "8", "nine": "9"}
_SPOKEN = rf"(?:(?:double|triple)\s)?(?:\d(?!\d)|(?:{'|'.join(_WORDS)})\b)"
_ALONE = r"(?<!\d)(?<!\d[.,:-])"  # not the tail of a longer number, an amount, a time or a date
_PHONE = re.compile(
    "|".join(
        (
            rf"(?<!\w){_SPOKEN}(?:[\s,.-]{{1,3}}{_SPOKEN}){{6,14}}(?!\w)",  # digit by digit, as figures or words
            rf"{_ALONE}\+?\d{{11,15}}(?!\d)(?![.,]\d)",  # in one piece, with a country code
            rf"{_ALONE}(?!0\.)\(?(?:\+\d|0)(?:[\s().-]{{0,3}}\d){{8,14}}(?!\d)",  # +92 300 1234567, 0300-1234567
            rf"{_ALONE}(?:1[\s.-])?(?:\(\d{{3}}\)\s?|\d{{3}}[.-])\d{{3}}[.-]\d{{4}}(?!\d)",  # (415) 555-2671
            rf"{_ALONE}(?:\d{{1,3}}[\s-])?\d{{3}}[\s-]\d{{7}}(?!\d)",  # 92 300 1234567
        )
    ),
    re.IGNORECASE,
)
_PART = re.compile(rf"(double|triple)|(\d+|\b(?:{'|'.join(_WORDS)})\b)", re.IGNORECASE)
# One character for one, so that a match in the plain text has the same place in the original.
_PLAIN = {ord(c): "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212/"}
_PLAIN |= {
    ord(c): str(unicodedata.digit(c)) for start in (0x660, 0x6F0, 0xFF10) for c in map(chr, range(start, start + 10))
}
_SAME_NUMBER = 10  # +92 300 1234567 and 0300 1234567 are one number: compare the last digits

# A run: digit groups (figures, or digits spoken one by one) joined as a number is written. Not the tail of an amount,
# a time or a date ("2.45", "22:00"): those join with no space, and a cut never falls there.
# Not part of a word or an id either ("93e0", "f7", "b9c6-5388").
_GROUP = rf"(?:\+|\b)(?:\d+(?!\w)|(?:(?:double|triple)\s)?(?:{'|'.join(_WORDS)})\b)"
_RUN = re.compile(rf"(?<![\w.,:])(?<!\w-){_GROUP}(?:[\s,.()-]{{1,3}}\(?{_GROUP}\)?)*", re.IGNORECASE)
_ONE_GROUP = re.compile(_GROUP, re.IGNORECASE)
_LONGEST = 17  # digits in the longest number with its country code and an international prefix


def _valid(part: str, region: str | None) -> bool:
    """A valid phone number of ``region``, or of any country when written with its country code."""
    digits = _digits_all(part)
    international = part.lstrip("(").startswith("+") or digits.startswith("00")
    if not international and region is None:
        return False
    number = "+" + (digits[2:] if digits.startswith("00") else digits) if international else digits
    try:
        return phonenumbers.is_valid_number(phonenumbers.parse(number, None if international else region))
    except phonenumbers.NumberParseException:
        return False


def _cuts(plain: str, start: int, end: int, region: str | None) -> list[tuple[int, int]]:
    """In the run ``plain[start:end]``, the parts that are valid numbers: the cut covering the most digits, then the
    one with fewer parts, then the earliest. A cut falls only where the groups are apart (a space, dash or bracket)."""
    groups = [(m.start(), m.end(), len(_digits_all(m[0]))) for m in _ONE_GROUP.finditer(plain, start, end)]
    # A digit read on its own, as a word or a figure: next to a number it is part of how the number was read.
    loose = [count == 1 or not plain[a].isdigit() for a, _, count in groups]

    def apart(i: int) -> bool:  # may a part end after group i?
        return i == len(groups) - 1 or bool(re.search(r"[\s()-]", plain[groups[i][1] : groups[i + 1][0]]))

    Choice = tuple[int, int, tuple[tuple[int, int], ...]]  # (digits covered, -parts, the parts)
    best: list[Choice | None] = [(0, 0, ())] + [None] * len(groups)  # best[i]: the first i groups

    def offer(i: int, choice: Choice) -> None:
        held = best[i]
        if held is None or choice[:2] > held[:2]:  # a tie keeps the earlier parts
            best[i] = choice

    for i in range(len(groups)):
        here = best[i]
        if here is None:
            continue
        offer(i + 1, here)  # group i in no part
        if i and not apart(i - 1):
            continue
        size = 0
        for j in range(i, len(groups)):
            size += groups[j][2]
            if size > _LONGEST:
                break
            if apart(j) and _valid(plain[groups[i][0] : groups[j][1]], region):
                first = groups[i][0] - (plain[groups[i][0] - 1 : groups[i][0]] == "(")  # "(415) 555-2671" whole
                offer(j + 1, (here[0] + size, here[1] - 1, (*here[2], (first, groups[j][1]))))
    parts = list(best[-1][2]) if best[-1] else []
    inside = [[i for i, (a, b, _) in enumerate(groups) if first <= a and b <= last] for first, last in parts]
    taken = {i for groups_in in inside for i in groups_in}
    return [
        _with_loose_digits(part, groups, loose, taken, groups_in) for part, groups_in in zip(parts, inside, strict=True)
    ]


def _with_loose_digits(
    part: tuple[int, int], groups: list[tuple[int, int, int]], loose: list[bool], taken: set[int], inside: list[int]
) -> tuple[int, int]:
    """The part, with the digits read one by one right before and after it (a number read with a zero to spare),
    up to another part: privacy first, they are not left in the text (T005)."""
    first, last = inside[0], inside[-1]
    while first > 0 and loose[first - 1] and first - 1 not in taken:
        first -= 1
    while last < len(groups) - 1 and loose[last + 1] and last + 1 not in taken:
        last += 1
    return min(part[0], groups[first][0]), max(part[1], groups[last][1])


def _kind(name: str) -> str:
    if set(re.split(r"[_-]", name)) & set(_WORDS):
        raise ValueError(f"{name!r} would put a number into every label")
    return name


def _region(code: str) -> str:
    """A country libphonenumber knows, as its two-letter code."""
    if code.upper() not in phonenumbers.SUPPORTED_REGIONS:
        raise ValueError(f"region {code!r} is not a known two-letter country code (such as PK or US)")
    return code.upper()


# What identifies the call and ties its events together. All else is read, also fields this version does not know.
_CALL_KEEPS = {"schema_version", "call_id", "source", "started_at", "ended_at", "audio", "gaps"}
# signature: the model's opaque state, base64; a pattern hitting it would break the replay (ADR-10). role: a note's.
_EVENT_KEEPS = {"type", "seq", "offset_ms", "id", "call_id", "name", "speaker", "recogniser", "ok", "signature", "role"}


class Redaction(Model):
    """The ``redact`` section of the configuration."""

    model_config = ConfigDict(extra="forbid")

    phones: bool = True
    # The project's country: phone numbers are cut where its numbering plan says they end (Milestone 9).
    region: Annotated[str, AfterValidator(_region)] | None = None
    patterns: dict[Annotated[str, Field(pattern=r"^[a-z][a-z_-]*$"), AfterValidator(_kind)], list[Pattern]] = {}


def has_phone(text: str) -> bool:
    return _PHONE.search(text.replace("_", " ").translate(_PLAIN)) is not None


def _digits_all(text: str) -> str:
    out, times = "", 1
    for repeat, part in _PART.findall(text):
        if repeat:
            times = 2 if repeat.lower() == "double" else 3
        else:
            out, times = out + _WORDS.get(part.lower(), part) * times, 1
    return out


def _digits(text: str) -> str:
    return _digits_all(text)[-_SAME_NUMBER:]


def _letters(n: int) -> str:
    return (_letters(n // 26 - 1) if n >= 26 else "") + chr(ord("A") + n % 26)


class _Labels:
    def __init__(self, settings: Redaction) -> None:
        self._phones = settings.phones
        self._region = settings.region
        self._patterns = [(k, re.compile(p, re.IGNORECASE)) for k, ps in settings.patterns.items() for p in ps]
        self._known: dict[str, dict[str, str]] = {}
        self.count: Counter[str] = Counter()

    def _label(self, kind: str, same: str) -> str:
        self.count[kind] += 1
        known = self._known.setdefault(kind, {})
        return known.setdefault(same, f"[{kind}-{_letters(len(known))}]")

    def _replacer(self, kind: str, key: Callable[[str], str]) -> Callable[[re.Match[str]], str]:
        return lambda match: self._label(kind, key(match[0]))

    def clean(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {self.clean(k): self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            for kind, pattern in self._patterns:
                value = pattern.sub(self._replacer(kind, lambda t: " ".join(t.casefold().split())), value)
            return self._phones_out(value) if self._phones else value
        return value  # a number stays a number: as a label it would change what a test compares

    def _phones_out(self, text: str) -> str:
        plain = text.translate(_PLAIN)
        parts = [part for run in _RUN.finditer(plain) for part in _cuts(plain, run.start(), run.end(), self._region)]
        out, done = [], 0
        for start, end in parts:  # valid numbers; what lies between them is judged by the patterns, as before
            out += [
                self._patterns_out(text[done:start], plain[done:start]),
                self._label("phone", _digits(plain[start:end])),
            ]
            done = end
        return "".join([*out, self._patterns_out(text[done:], plain[done:])])

    def _patterns_out(self, text: str, plain: str) -> str:
        out, done = [], 0
        for match in _PHONE.finditer(plain):
            out += [text[done : match.start()], self._label("phone", _digits(match[0]))]
            done = match.end()
        return "".join([*out, text[done:]])


def redact(call: CallRecord, settings: Redaction | None = None) -> tuple[CallRecord, dict[str, int]]:
    """The call without them, and how often each kind was replaced. The audio is not touched."""
    labels = _Labels(settings or Redaction())
    data = call.model_dump(mode="json", exclude_unset=True)
    for key, value in data.items():
        if key == "events":
            data[key] = [{k: v if k in _EVENT_KEEPS else labels.clean(v) for k, v in e.items()} for e in value]
        elif key not in _CALL_KEEPS:
            data[key] = labels.clean(value)
    if not labels.count:
        return call, {}
    replaced = ", ".join(f"{kind} x{count}" for kind, count in labels.count.items())
    data["gaps"] = [*call.gaps, f"replaced on import: {replaced}"]
    return parse(CallRecord, data), dict(labels.count)
