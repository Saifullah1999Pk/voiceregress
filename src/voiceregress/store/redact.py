"""Taking phone numbers, and whatever else a project names, out of a call before it is stored.

The same number always gets the same label, however it was written, so a test can still tell two numbers apart. Labels
use letters: a digit in one would look like a number the caller had said. Where a run of digits could be prices or a
phone number, only shapes that phone numbers have are replaced.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from typing import Annotated, Any

from pydantic import AfterValidator, ConfigDict, Field

from voiceregress.schema.base import Model, Pattern, parse
from voiceregress.schema.calls import CallRecord

_WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_WORDS |= {"six": "6", "seven": "7", "eight": "8", "nine": "9"}
_SPOKEN = rf"(?:(?:double|triple)\s)?(?:\d(?!\d)|(?:{'|'.join(_WORDS)})\b)"
_ALONE = r"(?<!\d)(?<!\d[.,:-])"  # not the tail of a longer number, a price, a time or a date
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


def _kind(name: str) -> str:
    if set(re.split(r"[_-]", name)) & set(_WORDS):
        raise ValueError(f"{name!r} would put a number into every label")
    return name


# What identifies the call and ties its events together. All else is read, also fields this version does not know.
_CALL_KEEPS = {"schema_version", "call_id", "source", "started_at", "ended_at", "audio", "gaps"}
# signature: the model's opaque state, base64; a pattern hitting it would break the replay (ADR-10). role: a note's.
_EVENT_KEEPS = {"type", "seq", "offset_ms", "id", "call_id", "name", "speaker", "recogniser", "ok", "signature", "role"}


class Redaction(Model):
    """The ``redact`` section of the configuration."""

    model_config = ConfigDict(extra="forbid")

    phones: bool = True
    patterns: dict[Annotated[str, Field(pattern=r"^[a-z][a-z_-]*$"), AfterValidator(_kind)], list[Pattern]] = {}


def has_phone(text: str) -> bool:
    return _PHONE.search(text.replace("_", " ").translate(_PLAIN)) is not None


def _digits(text: str) -> str:
    out, times = "", 1
    for repeat, part in _PART.findall(text):
        if repeat:
            times = 2 if repeat.lower() == "double" else 3
        else:
            out, times = out + _WORDS.get(part.lower(), part) * times, 1
    return out[-_SAME_NUMBER:]


def _letters(n: int) -> str:
    return (_letters(n // 26 - 1) if n >= 26 else "") + chr(ord("A") + n % 26)


class _Labels:
    def __init__(self, settings: Redaction) -> None:
        self._phones = settings.phones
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
        work, out, done = text.translate(_PLAIN), [], 0
        while match := _PHONE.search(work, done):
            start, end = match.span()
            if _MORE_DIGITS.match(work, end):
                end = _first_number_ends(work, start, end)
            out += [text[done:start], self._label("phone", _digits(work[start:end]))]
            work, done = _blank(work, start, end), end
        return "".join([*out, text[done:]])


# A match followed by more digit groups may have run into the next number: a pattern takes as many digits as a phone
# number can have. "0300 1234567 0301 7654321" would leave "7654321" behind.
_MORE_DIGITS = re.compile(r"[\s().,-]{1,3}\d")
_GROUP_END = re.compile(r"\d(?=([\s().,-]{1,3})\d)")


def _blank(work: str, start: int, end: int) -> str:
    """A replaced number is no longer a digit before what follows it: the next number can start right after it,
    although a number after a digit and a dash is otherwise taken for the tail of a longer one (_ALONE)."""
    return work[:start] + "\0" * (end - start) + work[end:]


def _first_number_ends(work: str, start: int, end: int) -> int:
    """Where the first of two numbers side by side ends: at a gap after which the rest starts a phone number, the
    first part being one too. A full stop or comma is the likelier gap; then the earliest. Otherwise ``end``."""
    gaps = []
    for gap in _GROUP_END.finditer(work, start, end):
        cut, after = gap.end(), gap.end() + len(gap[1])
        rest = _PHONE.match(_blank(work, start, cut), after)
        if _PHONE.fullmatch(work, start, cut) and rest and rest.end() > end:
            gaps.append((not re.search(r"[.,]", gap[1]), cut))
    return min(gaps)[1] if gaps else end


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
