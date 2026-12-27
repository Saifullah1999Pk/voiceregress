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

# A run: digit groups (figures, or digits spoken one by one) joined as a number is written; not part of a word or an id
# ("93e0", "f7", "b9c6-5388"), and not the tail of an amount, a time or a date ("2.45", "22:00").
_GROUP = rf"(?:\+|\b)(?:\d+(?!\w)|(?:(?:double|triple)\s)?(?:{'|'.join(_WORDS)})\b)"
_RUN = re.compile(rf"(?<![\w.,:])(?<!\w-){_GROUP}(?:[\s,.()-]{{1,3}}\(?{_GROUP}\)?)*", re.IGNORECASE)
_ONE_GROUP = re.compile(_GROUP, re.IGNORECASE)
_GOES_ON = re.compile(r"[.,:]\d")  # a decimal, a thousands group or a time goes on here: no number ends here
_LONGEST = 17  # digits in the longest number with its country code and an international prefix
_MOST_GROUPS = 64  # a longer run is a list or a dump, not a phone number: it is left to 0.2.0's patterns

Group = tuple[int, int, int, bool]  # start, end, digits, written in figures


def _valid(part: str, region: str | None) -> bool:
    """A valid phone number of ``region``, or of any country when written with ``+`` or ``00`` in front."""
    written = part.lstrip("(")
    international = written.startswith("+") or written.startswith("00")
    if not international and region is None:
        return False
    digits = _digits_all(part)
    number = "+" + (digits[2:] if written.startswith("00") else digits) if international else digits
    try:
        return phonenumbers.is_valid_number(phonenumbers.parse(number, None if international else region))
    except phonenumbers.NumberParseException:
        return False


def _apart(plain: str, groups: list[Group], i: int) -> bool:
    """May a number end after group ``i``: a space, a dash or a bracket follows, not a decimal, thousands or time."""
    if i == len(groups) - 1:
        return _GOES_ON.match(plain, groups[i][1]) is None
    return re.search(r"[\s()-]", plain[groups[i][1] : groups[i + 1][0]]) is not None


def _best_cut(plain: str, groups: list[Group], region: str | None) -> list[tuple[int, int]]:
    """The parts of a run that are valid numbers, as (first group, last group): the cut covering the most digits,
    then the one with fewer parts, then the one whose parts start earlier."""
    Key = tuple[int, int, int]  # digits covered, -parts, -sum of the parts' starts
    best: list[tuple[Key, int, tuple[int, int] | None] | None] = [((0, 0, 0), -1, None)] + [None] * len(groups)

    def offer(i: int, key: Key, back: int, part: tuple[int, int] | None) -> None:
        held = best[i]
        if held is None or key > held[0]:
            best[i] = (key, back, part)

    for i in range(len(groups)):
        here = best[i]
        if here is None:
            continue
        offer(i + 1, here[0], i, None)  # group i in no part
        if i and not _apart(plain, groups, i - 1):
            continue
        size = 0
        for j in range(i, len(groups)):
            size += groups[j][2]
            if size > _LONGEST:
                break
            if _apart(plain, groups, j) and _valid(plain[groups[i][0] : groups[j][1]], region):
                digits, parts, starts = here[0]
                offer(j + 1, (digits + size, parts - 1, starts - groups[i][0]), i, (i, j))
    found, at = [], len(groups)
    while at > 0:
        held = best[at]
        assert held is not None
        if held[2] is not None:
            found.append(held[2])
        at = held[1]
    return found[::-1]


def _run_spans(
    plain: str, start: int, end: int, before: list[re.Match[str]], region: str | None
) -> list[tuple[int, int]] | None:
    """The numbers to replace in the run ``plain[start:end]``; None to replace what 0.2.0's patterns found there.

    The numbering plan may only refine what the patterns found (``before``): every digit they took up to the end of the
    last valid number must be in a valid number, and after it only whole groups of two or more figures, set apart, are
    let go (an amount, a time, a date). A number the patterns did not see is taken only when the whole run is one
    valid number ("415 555 0132"), never carved out of a longer run (a list of amounts)."""
    groups = [
        (m.start(), m.end(), len(_digits_all(m[0])), m[0][-1].isdigit()) for m in _ONE_GROUP.finditer(plain, start, end)
    ]
    if len(groups) > _MOST_GROUPS:
        return None if before else []
    parts = _best_cut(plain, groups, region)
    spans = [(groups[i][0] - (plain[groups[i][0] - 1 : groups[i][0]] == "("), groups[j][1]) for i, j in parts]
    if not before:
        return spans if [(i, j) for i, j in parts] == [(0, len(groups) - 1)] else []
    if not parts:
        return None
    covered = {k for i, j in parts for k in range(i, j + 1)}
    last = parts[-1][1]
    n = 0
    for k, (a, b, count, figures) in enumerate(groups):
        while n < len(before) and before[n].end() <= a:  # the patterns' matches are in order and do not overlap
            n += 1
        if k in covered or n == len(before) or before[n].start() >= b:
            continue
        if k < last or not (figures and count >= 2 and _apart(plain, groups, k - 1)):
            return None
    return spans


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
        before = list(_PHONE.finditer(plain))  # 0.2.0's patterns: the floor of what is replaced
        spans: list[tuple[int, int]] = []
        decided: set[int] = set()
        n = 0
        for run in _RUN.finditer(plain):
            while n < len(before) and before[n].end() <= run.start():
                n += 1
            mine: list[int] = []
            while n + len(mine) < len(before) and before[n + len(mine)].start() < run.end():
                mine.append(n + len(mine))
            found = _run_spans(plain, run.start(), run.end(), [before[n] for n in mine], self._region)
            spans += [before[n].span() for n in mine] if found is None else found
            decided.update(mine)
        spans += [m.span() for n, m in enumerate(before) if n not in decided]
        out, done = [], 0
        for start, end in _merged(spans):
            out += [text[done:start], self._label("phone", _digits(plain[start:end]))]
            done = end
        return "".join([*out, text[done:]])


def _merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(end, out[-1][1]))
        else:
            out.append((start, end))
    return out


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
