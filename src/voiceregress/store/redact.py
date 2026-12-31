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

import dataclasses
import datetime
import functools
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable
from typing import Annotated, Any, Protocol

import phonenumbers
from pydantic import AfterValidator, ConfigDict, Field, model_validator

from voiceregress.schema.base import Model, Pattern, parse
from voiceregress.schema.calls import CallRecord, ToolCallEvent

_WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_WORDS |= {"six": "6", "seven": "7", "eight": "8", "nine": "9"}
_SPOKEN = rf"(?:(?:double|triple)\s)?(?:\d(?!\d)|(?:{'|'.join(_WORDS)})\b)"
_ALONE = r"(?<!\d)(?<!\d[.,:-])"  # not the tail of a longer number, an amount, a time or a date
_PHONE = re.compile(
    "|".join(
        (
            rf"(?<!\w){_SPOKEN}(?:[\s,.-]{{1,3}}{_SPOKEN}){{6,14}}(?!\w)",  # digit by digit, as figures or words
            rf"{_ALONE}\+?\d{{11,15}}(?!\d)(?![.,]\d)",  # in one piece, with a country code
            # +92 300 1234567, 0300-1234567; "00" stands for "+", so 0049 and +49 take as many digits (Milestone 34)
            rf"{_ALONE}(?!0\.)\(?(?:\+\d|00\d|0)(?:[\s().-]{{0,3}}\d){{8,14}}(?!\d)",
            rf"{_ALONE}(?:1[\s.-])?(?:\(\d{{3}}\)\s?|\d{{3}}[.-])\d{{3}}[.-]\d{{4}}(?!\d)",  # (415) 555-2671
            rf"{_ALONE}(?:\d{{1,3}}[\s-])?\d{{3}}[\s-]\d{{7}}(?!\d)",  # 92 300 1234567
        )
    ),
    re.IGNORECASE,
)
_PART = re.compile(rf"(double|triple)|(\d+|\b(?:{'|'.join(_WORDS)})\b)", re.IGNORECASE)
# One character for one, so that a match in the plain text has the same place in the original.
_PLAIN = {ord(c): "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212/"}
# 0.5.0 read Arabic-Indic, Extended Arabic-Indic and full-width digits as figures. What it replaced reading a text so
# stays replaced (Milestone 13, only ever adds).
_PLAIN_0_5 = _PLAIN | {
    ord(c): str(unicodedata.digit(c)) for start in (0x660, 0x6F0, 0xFF10) for c in map(chr, range(start, start + 10))
}


@functools.cache
def _plain() -> dict[int, str]:
    """Every decimal digit, in all of Unicode's scripts ("०३००" in Devanagari, "๐๓๐๐" in Thai), read as its figure
    (Milestone 13); superscript and circled digits are not decimal digits and stay. Built when first needed: looking
    through all of Unicode takes a quarter of a second, which a command that redacts nothing should not pay."""
    return _PLAIN | {
        c: str(unicodedata.digit(chr(c)))
        for c in range(sys.maxunicode + 1)
        if unicodedata.category(chr(c)) == "Nd" and not "0" <= chr(c) <= "9"
    }


_SAME_NUMBER = 10  # +92 300 1234567 and 0300 1234567 are one number: compare the last digits

# A run: digit groups (figures, or digits spoken one by one) joined as a number is written; not part of a word or an id
# ("93e0", "f7", "b9c6-5388"), and not the tail of an amount, a time or a date ("2.45", "22:00").
_GROUP = rf"(?:\+|\b)(?:\d+(?!\w)|(?:(?:double|triple)\s)?(?:{'|'.join(_WORDS)})\b)"
_RUN = re.compile(rf"(?<![\w.,:])(?<!\w-){_GROUP}(?:[\s,.()-]{{1,3}}\(?{_GROUP}\)?)*", re.IGNORECASE)
_ONE_GROUP = re.compile(_GROUP, re.IGNORECASE)
_GOES_ON = re.compile(r"[.,:]\d")  # a decimal, a thousands group or a time goes on here: no number ends here
_LONGEST = 17  # digits in the longest number with its country code and an international prefix
_DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}")
_JOINED = re.compile(r"\d[.:]\d")  # a decimal or a time: no carved number holds one
# Without its trunk prefix a number is taken only from this many digits: "30498" is a valid German number without
# its 0, and an amount (Milestone 14).
_WITHOUT_TRUNK_SHORTEST = 8
_WITHOUT_TRUNK_ONE_BLOCK = 10  # in one block: an amount of 8 or 9 figures is as likely (the review)


def _a_date(digits: str) -> bool:
    """Eight figures that are a date ("20241229", "29122024"): no number written without its trunk prefix."""
    if len(digits) != 8:
        return False
    for form in ("%Y%m%d", "%d%m%Y"):
        try:
            if 1900 <= datetime.datetime.strptime(digits, form).year <= 2099:
                return True
        except ValueError:
            pass
    return False


_A_NUMBER = 4  # past the patterns' match, a valid number goes on by a number's worth of digits, not by a quantity
_MOST_GROUPS = 64  # a longer run is a list or a dump, not a phone number: it is left to 0.2.0's patterns

Group = tuple[int, int, int, bool]  # start, end, digits, written in figures


@functools.lru_cache(maxsize=8192)
def _number(part: str, region: str | None) -> phonenumbers.PhoneNumber | None:
    """The valid phone number ``part`` is, of ``region``, or of any country when written with ``+`` or ``00``. Cached:
    cutting a run and labelling its parts read the same parts (the result is only read, never changed)."""
    written = part.lstrip("(")
    international = written.startswith("+") or written.startswith("00")
    if not international and region is None:
        return None
    digits = _digits_all(part)
    number = "+" + (digits[2:] if written.startswith("00") else digits) if international else digits
    try:
        parsed = phonenumbers.parse(number, None if international else region)
    except phonenumbers.NumberParseException:
        return None
    return parsed if phonenumbers.is_valid_number(parsed) else None


def _valid(part: str, region: str | None) -> bool:
    return _number(part, region) is not None


def _apart(plain: str, groups: list[Group], i: int) -> bool:
    """May a number end after group ``i``: a space, a dash or a bracket follows, not a decimal, thousands or time."""
    if i == len(groups) - 1:
        return _GOES_ON.match(plain, groups[i][1]) is None
    # A "+" starts a number, whatever stands before it ("5 00.+44 20 7946 0958"; the second review).
    return plain[groups[i + 1][0]] == "+" or re.search(r"[\s()-]", plain[groups[i][1] : groups[i + 1][0]]) is not None


def _best_cut(plain: str, groups: list[Group], valid: Callable[[int, int], bool]) -> list[tuple[int, int]]:
    """The parts of a run that are ``valid`` (given where they start and end), as (first group, last group): the cut
    covering the most digits, then the one with fewer parts, then the one whose parts start earlier."""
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
            if _apart(plain, groups, j) and valid(groups[i][0], groups[j][1]):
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


def _run_parts(plain: str, start: int, end: int, before: list[_Matched], region: str | None) -> list[tuple[int, int]]:
    """Valid numbers in the run ``plain[start:end]`` to replace besides what 0.2.0's patterns found (``before``).

    They only ever add to what is replaced (the second review: every rule that let a digit go opened a leak). In a run
    the patterns touched, a number must start inside one of their matches and have no ``+`` after its start. A number
    they missed entirely is taken when it is written as its country writes it ("415 555 0132", "1 415 555 0132"),
    whatever digits stand next to it, which stay (Milestone 10); a number with a comma inside is a list."""
    groups = [
        (m.start(), m.end(), len(_digits_all(m[0])), m[0][-1].isdigit()) for m in _ONE_GROUP.finditer(plain, start, end)
    ]
    if not groups or len(groups) > _MOST_GROUPS:
        return []

    def spans_of(parts: list[tuple[int, int]]) -> list[tuple[int, int]]:
        return [(groups[i][0] - (plain[groups[i][0] - 1 : groups[i][0]] == "("), groups[j][1]) for i, j in parts]

    # A number the patterns missed is taken when it is written as its country writes it, whatever digits stand next
    # to it, which stay (Milestone 10). It cuts no date and holds no "+" after its start; one starting inside their
    # match runs on past it by a number's worth of digits (a second number whose start they swallowed).
    dates = [m.span() for m in _DATE.finditer(plain, start, end)]
    seen: list[tuple[int, int]] = []

    def written_one(a: int, b: int) -> bool:
        alone = a == groups[0][0] and b == groups[-1][1]  # a whole run Milestone 9 took stays taken (add-only)
        if not alone and (
            "+" in plain[a + 1 : b] or _JOINED.search(plain, a, b) or any(c < b and a < d for c, d in dates)
        ):
            return False
        if any(m.start() <= a < m.end() for m in before) and not (
            any(m.start() < a < m.end() for m in before) and _beyond(plain, a, b, before) > 0
        ):
            return False
        beside = any(g[3] for g in groups if g[1] <= a or b <= g[0])  # other figures in the run, not words
        if _as_its_country_writes(plain[a:b], region, alone=alone, beside=beside):
            seen.append((a, b))
            return True
        return False

    chosen = spans_of(_best_cut(plain, groups, written_one))
    # Another valid number sharing digits with a chosen one and covering as many ("8821 8123" and "8123 4567"): the
    # cut cannot tell which is the number, and a doubt is replaced. A shorter one is a neighbour (the second review).
    size = {span: len(_digits_all(plain[span[0] : span[1]])) for span in seen}
    tied = [
        (a, b)
        for a, b in seen
        if any(c < b and a < d and size[(a, b)] >= len(_digits_all(plain[c:d])) for c, d in chosen)
    ]
    written = _merged(chosen + tied)
    if before:
        spans = spans_of(_best_cut(plain, groups, lambda a, b: _valid(plain[a:b], region)))
        kept: list[tuple[int, int]] = []
        for a, b in spans:
            match = next((m for m in before if m.start() <= a < m.end()), None)
            if match is None or "+" in plain[a + 1 : b]:
                continue
            after_one = [end for _, end in kept + written if match.start() <= end <= a]
            since = max([match.start(), *after_one])
            beyond = _beyond(plain, a, b, before)
            # It starts where the match starts or another number ends. Only the second of two numbers runs on past
            # the patterns, and only by a number's worth of digits; a date is never a number (the third review).
            runs_on = beyond == 0 or (after_one and since == max(after_one) and beyond >= _A_NUMBER)
            if not _digits_all(plain[since:a]) and runs_on and not _DATE.search(plain[a:b]):
                kept.append((a, b))
        return _merged(kept + written)
    return written


def _beyond(plain: str, a: int, b: int, before: list[_Matched]) -> int:
    """How many digits of ``plain[a:b]`` lie outside the patterns' matches."""
    outside, at = [], a
    for m in before:
        if m.end() <= at or m.start() >= b:
            continue
        outside.append(plain[at : max(at, m.start())])
        at = max(at, m.end())
    outside.append(plain[at:b])
    return sum(len(_digits_all(piece)) for piece in outside)


@functools.lru_cache(maxsize=8192)
def _as_its_country_writes(written: str, region: str | None, *, alone: bool = True, beside: bool = False) -> bool:
    """A valid number written with ``+`` or ``00``, or whose figures are those of its national format, trunk prefix
    included ("0300 1234567"), nothing with a comma inside. A number that is not ``alone`` in its run, or that starts
    with its country code and no ``+`` ("1 415 555 0132"), is also grouped as its country groups it, or written as one
    block: a list of amounts is rarely grouped like a phone number, and a quantity after the number is no group of it.
    Without its trunk prefix ("98765 43210" in India, "3001234567" in Pakistan) a number is taken only so grouped, in
    figures, with no other figures ``beside`` it in its run (words such as "One" after a full stop may be), and not a
    decimal or a date (Milestone 14): carved out of figures it would be taken from lists of amounts."""
    if "," in written or (not alone and _DATE.search(written)):
        return False
    if written.lstrip("(").startswith(("+", "00")):
        return _valid(written, region)
    if region is None:
        return False
    digits = _digits_all(written)
    found = _ONE_GROUP.findall(written)
    sizes = tuple(len(_digits_all(group)) for group in found)
    spoken = not all(group[-1].isdigit() for group in found)  # spoken digits are one group each: no grouping to see

    def blocks(text: str) -> tuple[int, ...]:
        return tuple(len(group) for group in re.findall(r"\d+", text))

    # Read as a national number, and, where the digits start with the country's code, as an international one: in
    # Germany "4915123456789" is also a valid national number, which keeps the 49 (the review).
    readings = [digits]
    if digits.startswith(str(phonenumbers.country_code_for_region(region))):
        readings.append("+" + digits)
    for reading in readings:
        try:
            number = phonenumbers.parse(reading, region)
        except phonenumbers.NumberParseException:
            continue
        if not phonenumbers.is_valid_number(number):
            continue
        national = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.NATIONAL)
        international = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
        code, nsn = str(number.country_code), phonenumbers.national_significant_number(number)
        if digits == re.sub(r"\D", "", national) and (alone or spoken or sizes in {blocks(national), (len(digits),)}):
            return True
        if digits == code + nsn and (spoken or sizes in {blocks(international), (len(code), len(nsn)), (len(digits),)}):
            return True
        without_code = blocks(international)[1:]  # "+91 98765 43210": (5, 5)
        # Without its trunk prefix: always so grouped, so a number word in the run ("4803493. One") is no way past the
        # grouping (the review); nor a decimal or a date. A country with no trunk prefix: its national rule above.
        trunk_left_off = not beside and digits == nsn and len(nsn) >= _WITHOUT_TRUNK_SHORTEST
        plainly = not _JOINED.search(written) and not _a_date(digits)
        in_one_block = len(nsn) >= _WITHOUT_TRUNK_ONE_BLOCK and sizes == (len(nsn),)
        if trunk_left_off and plainly and (sizes == without_code or in_one_block):
            return True
    return False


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
    # The tool arguments that hold personal data, by kind: their values are replaced wherever they are (Milestone 30).
    # A project's own add to the usual ones (ARGUMENTS), which default_arguments: false leaves out.
    arguments: dict[Annotated[str, Field(pattern=r"^[a-z][a-z_-]*$"), AfterValidator(_kind)], list[str]] = {}
    default_arguments: bool = True

    @model_validator(mode="after")
    def _one_kind_each(self) -> Redaction:
        if "phone" in self.arguments:
            raise ValueError("arguments: phone is the phone numbers' kind; give these values another kind")
        kinds: dict[str, str] = {}
        for kind, names in self.arguments.items():
            for name in names:
                if kinds.setdefault(name.casefold(), kind) != kind:
                    raise ValueError(f"arguments: {name!r} is under two kinds, {kinds[name.casefold()]} and {kind}")
        if self.default_arguments:
            usual = {name: kind for kind, names in ARGUMENTS.items() for name in names}
            for name, kind in kinds.items():
                if usual.get(name, kind) != kind:
                    raise ValueError(
                        f"arguments: {name!r} is one of the usual {usual[name]} arguments; to give it another kind, "
                        "set default_arguments: false"
                    )
        return self

    def all_arguments(self) -> dict[str, list[str]]:
        """The usual argument names (unless left out) and the project's own."""
        merged = {kind: list(names) for kind, names in ARGUMENTS.items()} if self.default_arguments else {}
        for kind, names in self.arguments.items():
            merged.setdefault(kind, []).extend(names)
        return merged


# Argument names that hold a person's data in most agents. Not a bare "name": a tool may name a thing with it.
ARGUMENTS = {
    "name": ["customer_name", "caller_name", "full_name", "first_name", "last_name", "contact_name"],
    "address": ["address", "street_address", "home_address"],
    "email": ["email", "email_address"],
}
_A_LABEL = re.compile(r"\[[a-z][a-z_-]*-[A-Z]+\]")


def _class_of(codes: list[int]) -> str:
    """A regex character class body for these code points, as ranges."""
    out, start, last = [], None, None
    for code in [*codes, -2]:
        if start is not None and code == last + 1:  # type: ignore[operator]
            last = code
            continue
        if start is not None:
            out.append(re.escape(chr(start)) + ("-" + re.escape(chr(last)) if last != start else ""))  # type: ignore[arg-type]
        start = last = code
    return "".join(out)


# The marks that complete a letter (an Indic vowel sign, an accent written apart): part of a word, though not \w.
_MARKS = _class_of([c for c in range(0x300, 0x10000) if unicodedata.category(chr(c)).startswith("M")])
_IN_WORD = rf"[\w{_MARKS}]"
_BETWEEN = rf"(?:[^\w{_MARKS}]|_)"  # what may stand between a value's words, written another way
# Values that say no name was given, and words of such values: they would replace ordinary words everywhere.
_PLACEHOLDERS = {
    "unknown", "n a", "none", "null", "not given", "not provided", "not available", "not specified",
    "anonymous", "guest", "customer", "caller", "user", "test", "tbd", "name", "customer name", "full name",
    "first name", "last name", "no name",
}  # fmt: skip
# and the words that go with them ("the caller", "my name")
_FILLER = {"the", "a", "an", "my", "our", "your"}
_PLACEHOLDER_WORDS = {word for value in _PLACEHOLDERS for word in value.split()} | _FILLER
# Titles: a value of nothing else names no one.
_TITLES = {"mr", "mrs", "ms", "miss", "dr", "sir", "madam", "prof", "jr", "sr"}
# Particles, which are also surnames and first names ("Le", "Van", "Al"): a value of one is replaced, but never alone
# as a word of a longer name, as no title is.
_NAME_PARTICLES = {
    "de", "del", "della", "la", "le", "van", "von", "der", "den", "bin", "bint", "binti", "al", "el", "ul", "da", "di",
    "du", "dos", "das", "the", "and", "of",
}  # fmt: skip
_NOT_ALONE = _TITLES | _NAME_PARTICLES


def _words(text: str) -> list[str]:
    """Runs of letters, figures and the marks that complete letters."""
    out: list[str] = []
    word = ""
    for ch in text:
        if ch.isalnum() or unicodedata.category(ch).startswith("M"):
            word += ch
        else:
            out, word = ([*out, word] if word else out), ""
    return [*out, word] if word else out


def _no_name(text: str, kind: str) -> bool:
    """A value that names no one: no letter, a placeholder, placeholder words (with filler such as "the", which alone
    can be a name: "An"), or (a name) only titles and placeholder words."""
    words = [w.casefold() for w in _words(text)]
    if not any(ch.isalpha() for ch in text) or " ".join(words) in _PLACEHOLDERS:
        return True
    if all(w in _PLACEHOLDER_WORDS for w in words) and not all(w in _FILLER for w in words):
        return True
    return kind == "name" and all(w in _TITLES or (w in _PLACEHOLDER_WORDS and w not in _FILLER) for w in words)


def _not_cutting_labels(text: str, pattern: re.Pattern[str], replace: Callable[[re.Match[str]], str]) -> str:
    """``pattern`` replaced in ``text``, but never where a match would cut into a label already there."""
    labels = [m.span() for m in _A_LABEL.finditer(text)]

    def whole(match: re.Match[str]) -> str:
        a, b = match.span()
        if any(a < end and b > start and not (a <= start and b >= end) for start, end in labels):
            return match[0]
        return replace(match)

    return pattern.sub(whole, text)


def _always(key: str) -> Callable[[str], str]:
    """The key of every writing of a value the agent gave its tools: one label for all of them."""
    return lambda _: key


def _captured(call: CallRecord, arguments: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Each kind and value the agent passed to a tool under one of the named arguments, at any depth."""
    names = {name.casefold(): kind for kind, listed in arguments.items() for name in listed}
    found: list[tuple[str, str]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                kind = names.get(str(key).casefold())
                if kind is not None and isinstance(inner, str):
                    text = " ".join(inner.split())
                    if (
                        len(text) >= 2
                        and not _no_name(text, kind)
                        and not _A_LABEL.fullmatch(text)
                        and (kind, text) not in found
                    ):
                        found.append((kind, text))
                walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)

    for event in call.events:
        if isinstance(event, ToolCallEvent):
            walk(event.arguments)
    return found


def has_phone(text: str, region: str | None = None) -> bool:
    """Would redaction with this country replace a phone number in ``text``, an id: underscores, and a dash after a
    letter ("call-415..."), read as spaces."""
    # Not inside a UUID, whose shape redaction must see (Milestone 20; masking it hid the digits a match starts from).
    pieces, at = [], 0
    for uuid in _HEX_ID.finditer(text):
        pieces += [re.sub(r"_|(?<=[^\W\d_])-", " ", text[at : uuid.start()]), uuid[0]]
        at = uuid.end()
    plain = "".join([*pieces, re.sub(r"_|(?<=[^\W\d_])-", " ", text[at:])])
    # And without the UUIDs: a number right after one ("-0300-1234567") is read on its own (the third review).
    alone = re.sub(r"_|(?<=[^\W\d_])-", " ", _HEX_ID.sub(" ", text))
    return any(_Labels(Redaction(region=region))._phones_out(form) != form for form in (plain, alone))


def _digits_all(text: str) -> str:
    out, times = "", 1
    for repeat, part in _PART.findall(text):
        if repeat:
            times = 2 if repeat.lower() == "double" else 3
        else:
            out, times = out + _WORDS.get(part.lower(), part) * times, 1
    return out


def _keys(part: str, region: str | None) -> tuple[str, ...]:
    """What tells a replaced number from another: its last digits as written (0.4.0's key, always first), then, if it
    is a valid number, its last digits written with its country code ("06 12 34 56 78" in FR as "+33 6 12 34 56 78")."""
    written = _digits_all(part)[-_SAME_NUMBER:]
    number = _number(part, region)
    if number is None:
        return (written,)
    international = f"{number.country_code}{phonenumbers.national_significant_number(number)}"[-_SAME_NUMBER:]
    return (written,) if international == written else (written, international)


def _letters(n: int) -> str:
    return (_letters(n // 26 - 1) if n >= 26 else "") + chr(ord("A") + n % 26)


class _Labels:
    def __init__(self, settings: Redaction) -> None:
        self._phones = settings.phones
        self._region = settings.region
        self._patterns = [(k, re.compile(p, re.IGNORECASE)) for k, ps in settings.patterns.items() for p in ps]
        self._captured: list[tuple[str, str, re.Pattern[str]]] = []  # kind, the value's key, where it stands
        self._known: dict[str, dict[str, str]] = {}
        self._made: Counter[str] = Counter()
        self.count: Counter[str] = Counter()

    def _label(self, kind: str, *same: str) -> str:
        """The label of the first of these keys already seen, or a new one. Every key is then remembered for it, but a
        key seen before keeps its label: two places that shared a label still do (Milestone 12, FR-002)."""
        self.count[kind] += 1
        known = self._known.setdefault(kind, {})
        label = next((known[key] for key in same if key in known), None)
        if label is None:
            label = f"[{kind}-{_letters(self._made[kind])}]"
            self._made[kind] += 1
        for key in same:
            known.setdefault(key, label)
        return label

    def _replacer(self, kind: str, key: Callable[[str], str]) -> Callable[[re.Match[str]], str]:
        return lambda match: self._label(kind, key(match[0]))

    def capture(self, captured: list[tuple[str, str]]) -> None:
        """Values the agent gave its tools: each replaced as whole words, whatever stands between them, the longest
        first, as written and as the patterns and phone numbers leave it (labels in it); a name's words too (not its
        titles, particles or placeholder words), each with the name's label (the first name's, for a word two names
        share)."""
        wholes, words = [], []
        counted = self.count.copy()  # cleaning the values here replaces nothing in the call
        for kind, value in captured:
            key = value.casefold()
            cleaned = self._others_out(value)
            forms = [(form, False) for form in (value, *(unicodedata.normalize(f, value) for f in ("NFC", "NFD")))]
            around = [w for w in _words(_A_LABEL.sub(" ", cleaned)) if any(ch.isalpha() for ch in w)]
            if cleaned != value and around:  # a value a pattern took wholly keeps that pattern's label
                forms.append((cleaned, False))
                if len(around) >= 2:
                    # its labels standing for any label of their kind, as the call may say a number otherwise; only
                    # with words enough around them that it is still this value, not another of the same kind
                    forms.append((cleaned, True))
            for form, any_label in dict.fromkeys(forms):
                pieces = re.split(f"({_A_LABEL.pattern})", form)
                parts = [
                    (rf"\[{re.escape(p[1:].rsplit('-', 1)[0])}-[A-Z]+\]" if any_label else re.escape(p))
                    if _A_LABEL.fullmatch(p)
                    else f"{_BETWEEN}+".join(map(re.escape, _words(p)))
                    for p in pieces
                ]
                body = f"{_BETWEEN}*".join(part for part in parts if part)
                if body:
                    wholes.append((len(form) - any_label, kind, key, body))  # the exact form first
            if kind == "name":
                alone = [
                    w
                    for w in _words(value)
                    if sum(ch.isalpha() for ch in w) >= 2
                    and w.casefold() not in _NOT_ALONE
                    and w.casefold() not in _PLACEHOLDER_WORDS - _FILLER  # "An", "My": given names too
                ]
                words += [(len(w), kind, key, re.escape(w)) for w in alone]
                titles = "|".join(sorted(_TITLES))
                # a surname that is a particle, last or first ("Thi Le", "Le Thi Hoa"), is said after a title ("Ms Le");
                # one inside a name is not
                ends = dict.fromkeys(_words(value)[:1] + _words(value)[-1:])
                particles = [w for w in ends if w.casefold() in _NAME_PARTICLES]
                words += [(len(w) + 3, kind, key, rf"(?:{titles})\.?{_BETWEEN}+{re.escape(w)}") for w in particles]
        self.count = counted
        for _, kind, key, pattern in sorted(wholes, key=lambda w: -w[0]) + sorted(words, key=lambda w: -w[0]):
            self._captured.append((kind, key, re.compile(rf"(?<!{_IN_WORD}){pattern}(?!{_IN_WORD})", re.IGNORECASE)))

    def _others_out(self, value: str) -> str:
        """The text with the patterns and phone numbers replaced."""
        for kind, pattern in self._patterns:
            value = pattern.sub(self._replacer(kind, lambda t: " ".join(t.casefold().split())), value)
        return self._phones_out(value) if self._phones else value

    def clean(self, value: Any, *, key: bool = False) -> Any:
        if isinstance(value, dict):
            return {self.clean(k, key=True): self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            value = self._others_out(value)
            if not key:  # last, so a name never takes part of a number or a pattern's text; an argument's name stays
                for kind, said, pattern in self._captured:
                    value = _not_cutting_labels(value, pattern, self._replacer(kind, _always(said)))
            return value
        return value  # a number stays a number: as a label it would change what a test compares

    def _phones_out(self, text: str) -> str:
        plain = text.translate(_plain())
        stretches = _stretches(plain, self._region)
        if (earlier := text.translate(_PLAIN_0_5)) != plain:  # digits of a script 0.5.0 did not read as figures
            stretches = _with(stretches, _stretches(earlier, self._region), plain)
        out, done = [], 0
        for _, _, inside in stretches:
            for a, b in inside:  # a label for each valid number ("[phone-A] [phone-B]"), or one for the stretch
                out += [text[done:a], self._label("phone", *_keys(plain[a:b], self._region))]
                done = b
        return "".join([*out, text[done:]])


Stretch = tuple[int, int, list[tuple[int, int]]]  # start, end, and the parts that get a label each


# An id of a UUID's shape (8-4-4-4-12 hexadecimal digits), standing alone: 0.2.0's pattern found "numbers" in such ids
# (Milestone 20). Only a shape this exact is an id. A looser one took phone numbers joined to an id by a dash or a
# slash, or glued to a few letters, for part of it (the review); 32 digits with no dashes can be a number glued to 22
# hexadecimal digits (the second review), so they stay as 0.10.0 left them; nor is a last group with no letter, which
# a phone number can fill ("deadbeef-cafe-babe-f00d-923001234567", the third review).
_CALL_DATE = re.compile(r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])")
_CALL_TIME = re.compile(r"-(?:[01]\d|2[0-3])[0-5]\d[0-5]\d(?!\d)")  # the "-hhmmss" after a call id's date
_HEX_ID = re.compile(
    r"(?<![0-9A-Fa-f])(?<![0-9A-Fa-f]-)[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-(?=[0-9]{0,11}[A-Fa-f])[0-9A-Fa-f]{12}"
    r"(?![0-9A-Fa-f])"
)


class _Matched(Protocol):
    """A stretch 0.2.0's patterns found: a match, or the part of one after a hexadecimal id."""

    def start(self) -> int: ...
    def end(self) -> int: ...
    def span(self) -> tuple[int, int]: ...


@dataclasses.dataclass(frozen=True)
class _Part:
    first: int
    last: int

    def start(self) -> int:
        return self.first

    def end(self) -> int:
        return self.last

    def span(self) -> tuple[int, int]:
        return self.first, self.last


def _outside_hex_ids(plain: str, region: str | None) -> list[_Matched]:
    """0.2.0's matches without their digits inside an id of a UUID's shape. What a match takes outside the id stays
    taken ("...f073 (11) 2345-6786": "(11) 2345-6786", the sweep), but a date ("-20261223" after a call's UUID)."""
    ids = [m.span() for m in _HEX_ID.finditer(plain)]
    found: list[_Matched] = []
    for match in _PHONE.finditer(plain):
        inside = [(a, b) for a, b in ids if a < match.end() and match.start() < b]
        if not inside:
            found.append(match)
            continue
        at = match.start()
        for a, b in [*inside, (match.end(), match.end())]:
            if at < a and (part := _outside_part(plain, at, min(a, match.end()), region)) is not None:
                found.append(part)
            at = max(at, b)
    return found


def _outside_part(plain: str, start: int, end: int, region: str | None) -> _Part | None:
    """The part of a match outside an id, from its first digit (with a bracket before it) to its last; none when it
    holds no digit, or is only a call id's date: "-yyyymmdd" right after the id and before "-hhmmss", that is no valid
    number of the region ("20120512" is a Danish mobile number; the third review)."""
    digits = [m.span() for m in re.finditer(r"\d+", plain[start:end])]
    if not digits:
        return None
    first, last = start + digits[0][0], start + digits[-1][1]
    stamped = plain[start:first] == "-" and _CALL_TIME.match(plain, last) is not None
    if (
        stamped
        and _CALL_DATE.fullmatch(plain[first:last])
        and (region is None or _number(plain[first:last], region) is None)
    ):
        return None
    return _Part(first - (plain[first - 1 : first] == "("), last)


def _stretches(plain: str, region: str | None) -> list[Stretch]:
    """Where ``plain`` holds phone numbers: 0.2.0's patterns, and the valid numbers of the region's numbering plan."""
    before = _outside_hex_ids(plain, region)  # 0.2.0's patterns: everything they find is replaced
    parts: list[tuple[int, int]] = []
    n = 0
    for run in _RUN.finditer(plain):
        while n < len(before) and before[n].end() <= run.start():
            n += 1
        mine: list[_Matched] = []
        while n + len(mine) < len(before) and before[n + len(mine)].start() < run.end():
            mine.append(before[n + len(mine)])
        parts += _run_parts(plain, run.start(), run.end(), mine, region)
    out: list[Stretch] = []
    parts.sort()
    k = 0
    for start, end in _merged([m.span() for m in before] + parts):
        while k < len(parts) and parts[k][0] < start:
            k += 1
        inside = []
        while k < len(parts) and parts[k][1] <= end:
            inside.append(parts[k])
            k += 1
        edges = [start, *(x for p in inside for x in p), end]
        joins = [plain[edges[k] : edges[k + 1]] for k in range(0, len(edges), 2)]
        if not inside or any(_ONE_GROUP.search(join) for join in joins):
            end = _cut_before_time(plain, start, end, region)
            inside = [(start, end)]  # digits no valid number holds: one label for the whole stretch, as 0.2.0
        out.append((start, end, inside))
    return out


# A time or an ISO date starting at a stretch's last group: no phone number holds a ":" or a date (Milestone 19).
_TIME_OR_DATE = re.compile(  # a clock time, or an ISO date of 1900-2099
    r"(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)|(?:19|20)\d\d-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])(?!\d)"
)
_WHOLE_NUMBER = 10  # without a country, the fewest digits before a time for them to be a whole number (the review)


def _cut_before_time(plain: str, start: int, end: int, region: str | None) -> int:
    """Where a stretch labelled whole ends, without its last group when that group, set apart by a space or ". ",
    starts a clock time or a date, and the digits before it are a whole number: a valid one of the region, or without
    a region a phone number to 0.2.0's patterns of at least 10 digits ("0300 0000001 22:00"; Milestone 19)."""
    groups = list(re.finditer(r"\d+", plain[start:end]))
    if len(groups) < 2:
        return end
    last = start + groups[-1].start()
    number = re.sub(r"[\s.]+$", "", plain[start:last])
    if not _TIME_OR_DATE.match(plain, last) or not plain[start + len(number) : last][-1:].isspace():
        return end
    if region is not None:
        whole = _number(number, region) is not None
    else:
        whole = bool(_PHONE.fullmatch(number)) and len(_digits_all(number)) >= _WHOLE_NUMBER
    return start + len(number) if whole else end


def _with(mine: list[Stretch], earlier: list[Stretch], plain: str) -> list[Stretch]:
    """``mine`` and the stretches of an earlier reading that hold a digit ``mine`` leaves; a stretch of ``mine`` that
    grows so gets one label for all of it. Both lists are in order, so one walk through each."""
    extra: list[tuple[int, int]] = []
    i = 0
    for a, b, _ in earlier:
        while i < len(mine) and mine[i][1] <= a:
            i += 1
        j, uncovered = i, False
        for digit in re.finditer(r"\d", plain[a:b]):
            at = a + digit.start()
            while j < len(mine) and mine[j][1] <= at:
                j += 1
            if j == len(mine) or at < mine[j][0]:
                uncovered = True
                break
        if uncovered:
            extra.append((a, b))
    if not extra:
        return mine
    out: list[Stretch] = []
    i = 0
    for start, end in _merged([(a, b) for a, b, _ in mine] + extra):
        own = []
        while i < len(mine) and mine[i][0] < end:
            own.append(mine[i])
            i += 1
        out.append(own[0] if len(own) == 1 and own[0][:2] == (start, end) else (start, end, [(start, end)]))
    return out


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
    settings = settings or Redaction()
    labels = _Labels(settings)
    labels.capture(_captured(call, settings.all_arguments()))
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
