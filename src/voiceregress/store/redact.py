"""Taking phone numbers, and whatever else a project names, out of a call before it is stored.

The same number always gets the same label, however it was written, so a test can still tell two numbers apart. Labels
use letters: a digit in one would look like a number the caller had said. Where a run of digits could be prices or a
phone number, only shapes that phone numbers have are replaced.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from typing import Annotated, Any

from pydantic import ConfigDict, Field

from voiceregress.schema.base import Model, Pattern, parse
from voiceregress.schema.calls import CallRecord

_WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_WORDS |= {"six": "6", "seven": "7", "eight": "8", "nine": "9"}
_SPOKEN = rf"(?:(?:double|triple)\s)?(?:\d(?!\d)|(?:{'|'.join(_WORDS)})\b)"
_ALONE = r"(?<![\w])(?<!\d[.,:-])"  # not the tail of a longer number, a price, a time or a date
_PHONE = re.compile(
    "|".join(
        (
            rf"{_ALONE}{_SPOKEN}(?:[\s,.-]{{1,3}}{_SPOKEN}){{6,14}}(?!\w)",  # digit by digit, as figures or words
            rf"{_ALONE}\+?\d{{9,15}}(?!\d)(?![.,]\d)",  # in one piece
            rf"{_ALONE}(?!0\.)\(?(?:\+\d|0)(?:[\s().\u2013-]{{0,3}}\d){{8,14}}(?!\d)",  # +92 300 1234567, 020 7946 0958
            rf"{_ALONE}(?:1[\s.-])?\(?\d{{3}}\)?[\s.-]\d{{3}}[\s.-]\d{{4}}(?!\d)",  # (415) 555-2671
            rf"{_ALONE}(?:\d{{1,3}}[\s-])?\d{{3}}[\s-]\d{{7}}(?!\d)",  # 92 300 1234567
        )
    ),
    re.IGNORECASE,
)
_PART = re.compile(rf"(double|triple)|(\d+|\b(?:{'|'.join(_WORDS)})\b)", re.IGNORECASE)

# What identifies the call and ties its events together. All else is read, also fields this version does not know.
_CALL_KEEPS = {"schema_version", "call_id", "source", "started_at", "ended_at", "audio", "gaps"}
_EVENT_KEEPS = {"type", "seq", "offset_ms", "id", "call_id", "name", "speaker", "recogniser", "ok"}


class Redaction(Model):
    """The ``redact`` section of the configuration."""

    model_config = ConfigDict(extra="forbid")

    phones: bool = True
    patterns: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$")], list[Pattern]] = {}


def has_phone(text: str) -> bool:
    return _PHONE.search(text.replace("_", " ")) is not None


def _digits(text: str) -> str:
    out, times = "", 1
    for repeat, part in _PART.findall(text):
        if repeat:
            times = 2 if repeat.lower() == "double" else 3
        else:
            out, times = out + _WORDS.get(part.lower(), part) * times, 1
    return out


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
            return {k: self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            for kind, pattern in self._patterns:
                value = pattern.sub(self._replacer(kind, lambda t: " ".join(t.casefold().split())), value)
            return _PHONE.sub(self._replacer("phone", _digits), value) if self._phones else value
        if self._phones and type(value) is int and 9 <= len(str(abs(value))) <= 15:
            return self._label("phone", str(value))
        return value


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
