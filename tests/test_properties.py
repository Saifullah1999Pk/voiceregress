"""Milestone 34: randomised checks of the riskiest code, on inputs nobody wrote. Phone redaction: a valid number of a
supported country, written any of the common ways in text with no other digits, leaves no digit; redacting twice
changes nothing; two writings of one number share one label. The schema: a call record and a test case survive a
save and read back."""

import copy
import re
from typing import Any

import phonenumbers
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from phonenumbers import PhoneNumberFormat, PhoneNumberType

from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase
from voiceregress.store.files import load_case, save_case
from voiceregress.store.redact import Redaction, redact

CASES = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.filter_too_much])
REGIONS = ["PK", "US", "GB", "IN", "FR", "DE", "AU", "BR"]
WORDS = ["call", "me", "on", "my", "number", "is", "please", "thanks", "ok", "the", "Sara", "yes", ",", ".", "?", "or"]
CALL: dict[str, Any] = {
    "schema_version": 1,
    "call_id": "call-1",
    "source": {"framework": "livekit", "agent_name": "demo", "importer": "test"},
    "started_at": "2026-12-31T10:00:00+05:00",
    "ended_at": "2026-12-31T05:01:00Z",
    "events": [],
}


@st.composite
def phone_numbers(draw: Any) -> tuple[str, phonenumbers.PhoneNumber]:
    """A valid mobile or fixed-line number of one of the regions, its last digits varied."""
    region = draw(st.sampled_from(REGIONS))
    kind = draw(st.sampled_from([PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE]))
    example = phonenumbers.example_number_for_type(region, kind)
    assume(example is not None)
    national = str(example.national_number)
    tail = draw(st.text("0123456789", min_size=3, max_size=3))
    number = phonenumbers.parse(f"+{example.country_code}{national[:-3]}{tail}")
    assume(phonenumbers.is_valid_number(number) and phonenumbers.region_code_for_number(number) == region)
    return region, number


def writings(number: phonenumbers.PhoneNumber) -> list[str]:
    """How a call's text may hold it: as its country writes it, with its code, and with other separators."""
    national = phonenumbers.format_number(number, PhoneNumberFormat.NATIONAL)
    international = phonenumbers.format_number(number, PhoneNumberFormat.INTERNATIONAL)
    return [
        national,
        international,
        phonenumbers.format_number(number, PhoneNumberFormat.E164),
        re.sub(r"[ ()]+", "-", national).strip("-"),
        re.sub(r"[ ()-]+", ".", national).strip("."),
        international.replace("+", "00", 1),
    ]


words = st.lists(st.sampled_from(WORDS), max_size=4).map(" ".join)


def a_call(*texts: str) -> CallRecord:
    data = copy.deepcopy(CALL)
    data["events"] = [
        {"type": "turn", "seq": n, "offset_ms": n * 100, "speaker": "caller", "text": text}
        for n, text in enumerate(texts, 1)
    ]
    return parse(CallRecord, data)


def texts_of(call: CallRecord) -> list[str]:
    return [event.text for event in call.events]  # type: ignore[union-attr]


@CASES
@given(phone_numbers(), st.data(), words, words)
def test_no_digit_of_a_number_is_left(found, data, before, after):
    region, number = found
    written = data.draw(st.sampled_from(writings(number)))
    redacted, _ = redact(a_call(f"{before} {written} {after}".strip()), Redaction(region=region))
    assert not re.search(r"\d", texts_of(redacted)[0]), (written, texts_of(redacted)[0])


@CASES
@given(phone_numbers(), st.data(), words)
def test_redacting_twice_changes_nothing(found, data, around):
    region, number = found
    written = data.draw(st.sampled_from(writings(number)))
    settings_ = Redaction(region=region)
    once, _ = redact(a_call(f"{around} {written}", f"and {written} {around}"), settings_)
    twice, counts = redact(once, settings_)
    assert texts_of(twice) == texts_of(once) and not counts


@CASES
@given(phone_numbers(), st.data())
def test_two_writings_of_one_number_share_one_label(found, data):
    region, number = found
    first, second = data.draw(st.permutations(writings(number)))[:2]
    redacted, _ = redact(a_call(f"my number is {first}", f"yes, {second}"), Redaction(region=region))
    labels = [re.findall(r"\[phone-[A-Z]+\]", text) for text in texts_of(redacted)]
    assert labels[0] == labels[1] and len(labels[0]) == 1, (first, second, texts_of(redacted))


# The schema
text = st.text(st.characters(blacklist_categories=("Cs",)), max_size=40)
ids = st.from_regex(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,15}", fullmatch=True)
test_ids = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._-]{0,15}", fullmatch=True)  # the schema's own rule


@st.composite
def call_records(draw: Any) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    for n in range(1, draw(st.integers(1, 8)) + 1):
        kind = draw(st.sampled_from(["turn", "turn", "tool"]))
        offset = n * 100
        if kind == "turn":
            speaker = draw(st.sampled_from(["caller", "agent"]))
            events.append(
                {"type": "turn", "seq": len(events) + 1, "offset_ms": offset, "speaker": speaker, "text": draw(text)}
            )
        else:
            call_id = f"t{n}"
            arguments = draw(st.dictionaries(ids, st.one_of(st.integers(-1000, 1000), text, st.booleans()), max_size=3))
            events.append(
                {"type": "tool_call", "seq": len(events) + 1, "offset_ms": offset, "id": call_id, "name": draw(ids),
                 "arguments": arguments}
            )  # fmt: skip
            events.append(
                {"type": "tool_result", "seq": len(events) + 1, "offset_ms": offset + 10, "call_id": call_id,
                 "ok": draw(st.booleans()), "content": draw(text)}
            )  # fmt: skip
    return {**copy.deepcopy(CALL), "events": events}


@CASES
@given(call_records())
def test_a_call_record_survives_a_save_and_read_back(data):
    call = parse(CallRecord, data)
    again = parse(CallRecord, call.model_dump(mode="json", exclude_unset=True))
    assert again == call


def narrow(words: str) -> bool:
    """A pattern the schema takes: not one that would flag almost any line ("x", "ok")."""
    return bool(words.strip()) and not any(re.search(re.escape(words), t, re.IGNORECASE) for t in ("", "x", "ok"))


@st.composite
def case_data(draw: Any) -> dict[str, Any]:
    expect = draw(
        st.lists(
            st.one_of(
                st.builds(lambda t: {"check": "tool_called", "tool": t}, ids),
                st.builds(lambda t: {"check": "tool_not_called", "tool": t}, ids),
                st.builds(lambda p: {"check": "not_said", "pattern": re.escape(p)}, text.filter(narrow)),
            ),
            min_size=1,
            max_size=3,
        )
    )
    return {
        "schema_version": 1,
        "test_id": draw(test_ids),
        "mode": "transcript",
        "origin": {"call_id": "call-1", "rule": draw(ids), "event_seq": draw(st.integers(1, 99))},
        "started_at": "2026-12-31T10:00:00+05:00",
        "agent_inputs": draw(st.dictionaries(ids, text, max_size=2)),
        "caller_lines": draw(st.lists(text.filter(str.strip), min_size=1, max_size=3)),
        "expect": expect,
    }


@CASES
@given(case_data())
def test_a_test_case_survives_a_save_and_read_back(tmp_path_factory, data):
    case = parse(TestCase, data)
    path = tmp_path_factory.mktemp("case") / "t.yaml"
    save_case(path, case)
    assert load_case(path) == case


# Found by the randomised check of test cases: the message said 'X' "matches every line".
def test_a_too_broad_pattern_is_refused_saying_what_it_matched():
    import pytest

    from voiceregress.schema.base import SchemaError

    data = {**case_data_example(), "expect": [{"check": "not_said", "pattern": "X"}]}
    with pytest.raises(SchemaError, match=r"'X' would match almost every line: it matches 'x'"):
        parse(TestCase, data)


def case_data_example() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "test_id": "t",
        "mode": "transcript",
        "origin": {"call_id": "call-1", "rule": "r", "event_seq": 1},
        "started_at": "2026-12-31T10:00:00+05:00",
        "caller_lines": ["hi"],
        "expect": [{"check": "tool_called", "tool": "book"}],
    }
