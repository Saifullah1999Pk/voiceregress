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
_SPOKEN_WORD = "|".join(_WORDS)
_SPOKEN = rf"(?:(?:double|triple)\s)?(?:\d(?!\d)(?![.,]\d)|(?:{_SPOKEN_WORD})\b)"  # "1,750" is no spoken 1
_ALONE = r"(?<!\d)(?<!\d[.,:-])"  # not the tail of a longer number, an amount, a time or a date
_FIGURE_GAP = r"(?:[\s()-]|(?<=\d\d)\.(?=\d{3}))"  # a dot only as in 0300.1234567: not "1.5", "12.50" or a full stop


def _phones(alone: str) -> re.Pattern[str]:
    return re.compile(
        "|".join(
            (
                rf"(?<!\w){_SPOKEN}(?:[\s,.-]{{1,3}}{_SPOKEN}){{6,14}}(?!\w)",  # digit by digit, as figures or words
                rf"{alone}\+?\d{{11,15}}(?!\d)(?![.,]\d)",  # in one piece, with a country code
                rf"{alone}(?!0\.)\(?(?:\+\d|0)(?:{_FIGURE_GAP}{{0,3}}\d){{8,14}}(?!\d)",  # 0300-1234567, +92 300 ...
                rf"{alone}(?:1[\s.-])?(?:\(\d{{3}}\)\s?|\d{{3}}[.-])\d{{3}}[.-]\d{{4}}(?!\d)",  # (415) 555-2671
                rf"{alone}(?:\d{{1,3}}[\s-])?\d{{3}}[\s-]\d{{7}}(?!\d)",  # 92 300 1234567
            )
        ),
        re.IGNORECASE,
    )


_PHONE = _phones(_ALONE)
_PHONE_NEXT = _phones("")  # right after a number just replaced: what follows is no tail of a longer number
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


def _all_digits(text: str) -> str:
    out, times = "", 1
    for repeat, part in _PART.findall(text):
        if repeat:
            times = 2 if repeat.lower() == "double" else 3
        else:
            out, times = out + _WORDS.get(part.lower(), part) * times, 1
    return out


def _digits(text: str) -> str:
    return _all_digits(text)[-_SAME_NUMBER:]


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
        work, out, done, after_number = text.translate(_PLAIN), [], 0, False
        while match := (after_number and _right_after(work, done)) or _PHONE.search(work, done):
            start, end = match.span()
            end = _whole_already(work, start, end)
            if _MORE.match(work, end):
                end = _first_number_ends(work, start, end)
            out += [text[done:start], self._label("phone", _digits(work[start:end]))]
            done, after_number = end, True
        return "".join([*out, text[done:]])


# Two numbers side by side: a pattern takes as many digits as a phone number can have, so it can run into the next
# number ("0300 1234567 0301 7654321" left "7654321"). A match followed by more digits is cut where it holds a whole
# number and the rest starts another.
_UNIT = rf"(?:\d|(?:double|triple|{_SPOKEN_WORD})\b)"
_BETWEEN = r"[\s().,+-]{1,3}"
_MORE = re.compile(rf"{_BETWEEN}{_UNIT}", re.IGNORECASE)
_GROUP_END = re.compile(rf"(?:\d|\b(?:{_SPOKEN_WORD})\b)(?=({_BETWEEN}){_UNIT})", re.IGNORECASE)
_GAP_AFTER = re.compile(r"[\s().,+-]{0,3}")
_WHOLE = 10  # digits a number needs before it is cut from another: short ones are left as they were matched


def _whole_already(work: str, start: int, end: int) -> int:
    """A number in figures that is whole before its last group, after a space, ends there: "0300 1234567 150"
    is a number and an amount. Numbers grouped as 020 7946 0958 or +1 415 555 2671 are not whole before theirs."""
    last = re.search(r"\s+[\d()-]+$", work[start:end])
    if not last or not re.search(r"\d{3}", work[start:end][: last.start()]):  # read digit by digit: every digit counts
        return end
    before = work[start : start + last.start()]
    digits = _all_digits(before)[2 if before.lstrip("(").startswith("00") else 0 :]  # 00 dials abroad: no digit of it
    return start + last.start() if len(digits) >= _WHOLE else end


def _right_after(work: str, done: int) -> re.Match[str] | None:
    """A phone number that starts within a gap of a number just replaced, as the second of two side by side."""
    gap = _GAP_AFTER.match(work, done)
    for at in range(done, (gap.end() if gap else done) + 1):
        if match := _PHONE_NEXT.match(work, at):
            return match
    return None


def _first_number_ends(work: str, start: int, end: int) -> int:
    """Where the first of two numbers side by side ends: at a gap with a whole number before it and a phone number
    after it. A full stop or comma is the likelier gap; then the earliest. Otherwise ``end``."""
    gaps = []
    for gap in _GROUP_END.finditer(work, start, end):
        cut = gap.end()
        if len(_all_digits(work[start:cut])) < _WHOLE:
            continue
        rest = next((m for at in range(cut + 1, cut + len(gap[1]) + 1) if (m := _PHONE_NEXT.match(work, at))), None)
        if rest:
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
