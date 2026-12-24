import json
import re

import pytest

from voiceregress.evaluation.numbers import said_numbers
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.store.redact import Redaction, has_phone, redact


def text_after(call_data, text, **options):
    call_data["events"][4]["text"] = text
    return redact(parse(CallRecord, call_data), parse(Redaction, options))[0].events[4].text


@pytest.mark.parametrize(
    "number",
    [
        "0300-1234567",
        "03001234567",
        "+92 300 1234567",
        "+923001234567",
        "92 300 1234567",
        "300 1234567",
        "(415) 555-2671",
        "415-555-2671",
        "+1 415 555 2671",
        "0 3 0 0, 1 2 3 4 5 6 7",
        "0-3-0-0-1-2-3-4-5-6-7",
        "zero three zero zero, one two three four five six seven",
        "oh three double zero one two three four five six seven",
        "020 7946 0958",
        "1-800-555-1234",
        "(0300) 1234567",
        "0300 \u2013 1234567",
        "0 3 double 0 1 2 3 4 5 6 7",
    ],
)
def test_phone_numbers_are_replaced(call_data, number):
    assert text_after(call_data, f"It is {number}, please.") == "It is [phone-A], please."


@pytest.mark.parametrize(
    "text",
    [
        "The total is 1,750 rupees.",
        "Karahi 1450 650 250 and 250.",
        "One is 1450, 650, 250, 250.",
        "1,50,000 rupees or 1500000.",
        "Deliver by 22:00 on 2026-12-18 15:44.",
        "It takes 40-45 minutes, 2 biryani, 1 raita.",
        "one two three, two karahi",
        "2.4567891011 litres",
        "Fee 0, tax 0, total 1450.",
    ],
)
def test_prices_and_times_stay(call_data, text):
    assert text_after(call_data, text) == text


def test_one_number_has_one_label_wherever_it_is(call_data):
    call_data["agent_inputs"] = {"contact": {"phone": "0300-1234567"}, "goal": "dinner"}
    call_data["events"][0]["text"] = "Mine is zero three zero zero one two three four five six seven."
    call_data["events"][5]["arguments"] = {"phones": ["03001234567", "0300 7654321"], "n": 3001234567, "minutes": 45}
    call_data["events"][6]["content"] = json.dumps({"ok": True, "message": "Call 0300-7654321."})
    call_data["outcome"]["reason"] = "gave 0300 1234567"
    call = parse(CallRecord, call_data)
    clean, replaced = redact(call)
    assert clean.agent_inputs == {"contact": {"phone": "[phone-A]"}, "goal": "dinner"}
    assert clean.events[0].text == "Mine is [phone-A]."
    assert clean.events[5].arguments == {
        "phones": ["[phone-A]", "[phone-B]"],
        "n": 3001234567,  # a number stays a number
        "minutes": 45,
    }
    assert json.loads(clean.events[6].content)["message"] == "Call [phone-B]."
    assert clean.outcome.reason == "gave [phone-A]"
    assert replaced == {"phone": 6}
    assert any("6" in gap and "phone" in gap for gap in clean.gaps)
    assert "1234567" not in clean.model_dump_json().replace('"n":3001234567', "")
    assert call.events[0].text.startswith("Mine is zero")  # the original is untouched


def test_the_structure_of_a_call_is_left_alone(call_data):
    call_data["events"][1]["id"] = call_data["events"][2]["call_id"] = "03001234567"
    call_data["source"]["agent_version"] = "03001234567"
    call = parse(CallRecord, call_data)
    clean, replaced = redact(call)
    assert clean == call
    assert replaced == {}


def test_a_project_adds_its_own_patterns(call_data):
    options = {"patterns": {"address": [r"House \d+[^.]*Islamabad"]}}
    line = "Send it to house 12, Street 4,\nIslamabad. House 12, street 4, Islamabad."
    assert text_after(call_data, line, **options) == "Send it to [address-A]. [address-A]."


def test_unknown_fields_are_cleaned_too(call_data):
    call_data["events"][4]["note"] = "0300-1234567"
    call_data["caller"] = {"number": "+923001234567"}
    clean, _ = redact(parse(CallRecord, call_data))
    assert "1234567" not in clean.model_dump_json()


def test_phones_can_be_left_in(call_data):
    assert text_after(call_data, "0300-1234567", phones=False) == "0300-1234567"


def test_redacting_twice_changes_nothing_more(call_data):
    call_data["events"][4]["text"] = "0300-1234567"
    once, _ = redact(parse(CallRecord, call_data))
    again, replaced = redact(once)
    assert again == once
    assert replaced == {}


def test_a_label_is_not_a_number_the_caller_said():
    assert said_numbers("It is [phone-A] and [phone-B].") == set()


@pytest.mark.parametrize("bad", [{"address": ["("]}, {"address": ["a*"]}, {"Bad Name": ["a"]}])
def test_a_pattern_that_cannot_work_is_refused(bad):
    with pytest.raises(SchemaError):
        parse(Redaction, {"patterns": bad})


@pytest.mark.parametrize(
    "text",
    [
        "Your order is 350 450 1200 rupees.",
        "items: 150 250 3500",
        "order 123456789 confirmed",
        "at 1766400000",
    ],
)
def test_runs_of_prices_and_ids_without_a_phone_shape_stay(call_data, text):
    assert text_after(call_data, text) == text


@pytest.mark.parametrize(
    "number",
    ["0300\u20111234567", "0300\u20141234567", "0300/1234567", "customer_03001234567", "x03001234567", "923001234567"],
)
def test_phone_numbers_hidden_by_odd_separators_are_replaced(call_data, number):
    assert "1234567" not in text_after(call_data, f"It is {number}.")


def test_whole_number_arguments_keep_their_type(call_data):
    call_data["events"][5]["arguments"] = {"total": 145000000, "minutes": 45}
    clean, _ = redact(parse(CallRecord, call_data))
    assert clean.events[5].arguments == {"total": 145000000, "minutes": 45}


def test_one_number_written_two_ways_has_one_label(call_data):
    call_data["events"][4]["text"] = (
        "0300 1234567 or +92 300 1234567 or \uff10\uff13\uff10\uff10\uff11\uff12\uff13\uff14\uff15\uff16\uff17"
    )
    clean, _ = redact(parse(CallRecord, call_data))
    assert clean.events[4].text == "[phone-A] or [phone-A] or [phone-A]"


def test_a_phone_number_as_a_key_is_replaced(call_data):
    call_data["agent_inputs"] = {"+923001234567": "home"}
    clean, _ = redact(parse(CallRecord, call_data))
    assert "1234567" not in clean.model_dump_json()


@pytest.mark.parametrize("kind", ["address2", "line-one", "zero"])
def test_a_label_name_cannot_hold_a_number(kind):
    with pytest.raises(SchemaError):
        parse(Redaction, {"patterns": {kind: ["a"]}})


def test_a_note_is_redacted_like_a_line(call_data):
    call_data["events"].insert(
        4,
        {"type": "note", "seq": 0, "offset_ms": 950, "role": "developer", "text": "Give your number 0300-1234567 now."},
    )
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    clean, _ = redact(parse(CallRecord, call_data))
    assert "1234567" not in clean.events[4].text and clean.events[4].role == "developer"


def test_a_signature_and_a_notes_role_are_never_redacted(call_data):
    """A broken signature puts the replay back in another state (ADR-10); a changed role fails the import."""
    call_data["events"][0]["signature"] = "MTIzNDU2Nzg5MDEyMzQ1Ng=="
    call_data["events"].insert(4, {"type": "note", "seq": 0, "offset_ms": 950, "role": "developer", "text": "Go on."})
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    settings = parse(Redaction, {"patterns": {"order": [r"\d{5,}", "MTIz", "dev"]}})
    clean, _ = redact(parse(CallRecord, call_data), settings)
    assert clean.events[0].signature == "MTIzNDU2Nzg5MDEyMzQ1Ng==" and clean.events[4].role == "developer"


def test_a_number_read_with_double_or_triple_has_the_label_of_its_figures(call_data):
    call_data["events"][4]["text"] = (
        "03001234567, oh three double zero one two three four five six seven. "
        "03000001234, zero three zero zero triple zero one two three four."
    )
    clean, _ = redact(parse(CallRecord, call_data))
    assert clean.events[4].text == "[phone-A], [phone-A]. [phone-B], [phone-B]."


def test_every_number_keeps_a_label_of_its_own_past_z(call_data):
    call_data["events"][4]["text"] = " ".join(f"0300 12345{n:02d}," for n in range(28))
    clean, counts = redact(parse(CallRecord, call_data))
    labels = clean.events[4].text.split()
    assert counts == {"phone": 28}
    assert len(set(labels)) == 28
    assert labels[25:] == ["[phone-Z],", "[phone-AA],", "[phone-AB],"]


@pytest.mark.parametrize("call_id", ["room_92_300_1234567", "call_0_3_0_0_1_2_3_4_5_6_7"])
def test_a_phone_number_joined_by_underscores_is_seen(call_id):
    assert has_phone(call_id)


@pytest.mark.parametrize("text", ["It is 12.03001234567 litres.", "Code 1,03001234567.", "At 3:03001234567."])
def test_the_tail_of_a_longer_number_is_not_a_phone_number(call_data, text):
    assert text_after(call_data, text) == text


@pytest.mark.parametrize(
    "text",
    [
        "0300 1234567 0301 7654321",
        "0300-1234567 0301-7654321",
        "0300 1234567. 0301 7654321.",
        "0300-1234567. 0301-7654321.",
        "0 3 0 0 1 2 3 4 5 6 7. 0 3 0 1 7 6 5 4 3 2 1.",
    ],
)
def test_two_phone_numbers_side_by_side_are_both_replaced_whole(call_data, text):
    out = text_after(call_data, text)
    assert re.findall(r"\d", out) == [], out  # no digit of either number is left
    assert re.findall(r"\[phone-[A-Z]+\]", out) == ["[phone-A]", "[phone-B]"], out


def test_a_number_next_to_a_phone_number_is_not_split_off_wrongly(call_data):
    assert text_after(call_data, "Call 0300 1234567 0301 7654321, or 0300 1234567.") == (
        "Call [phone-A] [phone-B], or [phone-A]."
    )


@pytest.mark.parametrize(
    ("text", "after"),
    [
        # the gap at a full stop is the likelier one, though a space comes first
        ("+92 300 0000001. 0 3 0 0 0 0 0 0 0 0 2. 0 3 0 0 0 0 0 0 0 0 3 6481", "[phone-A]. [phone-B]. [phone-C] 6481"),
        ("+92 300 0000001. 0 3 0 0 0 0 0 0 0 0 2", "[phone-A]. [phone-B]"),
        # a cut is taken only where the rest is a number that reaches past the first match
        ("0 3 0 0 0 0 0 0 0 0 1 0 3 0 0 0 0 0 0 0 0 2 03000000003", "[phone-A] [phone-B] [phone-C]"),
        # and only where the first part is a phone number too
        (
            "0300 0000001 0 3 0 0 0 0 0 0 0 0 2 and zero three zero zero zero zero zero zero zero zero three 2247",
            "[phone-A] [phone-B] and [phone-C] 2247",
        ),
        # right after a replaced number, a number is no tail of a longer one
        ("0300 000 0001-0300 0000002", "[phone-A]-[phone-B]"),
        ("0300 000 0001-03000000002", "[phone-A]-[phone-B]"),
    ],
)
def test_where_two_numbers_side_by_side_are_cut(call_data, text, after):
    assert text_after(call_data, text) == after


WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
STYLES = [
    lambda d: d,
    lambda d: f"{d[:4]} {d[4:]}",
    lambda d: f"{d[:4]}-{d[4:]}",
    lambda d: f"+92 {d[1:4]} {d[4:]}",
    lambda d: f"{d[:4]} {d[4:7]} {d[7:]}",
    lambda d: " ".join(d),
    lambda d: " ".join(WORDS[int(c)] for c in d),
]


@pytest.mark.parametrize("gap", [" ", ". ", ", ", "-", " and "])
def test_no_digit_of_two_numbers_side_by_side_is_left_in_any_writing(call_data, gap):
    numbers = iter(f"0300000{n:04d}" for n in range(1, 10**4))
    for first in STYLES:
        for second in STYLES:
            text = first(next(numbers)) + gap + second(next(numbers))
            left = re.sub(r"\[phone-[A-Z]+\]", "", text_after(call_data, text))
            assert not re.search(r"\d", left) and not set(left.lower().split()) & set(WORDS), (text, left)
