import json
import re
import sys
import unicodedata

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
    ("text", "after"),
    [
        # what comes after a number stays: a number read digit by digit is not cut inside
        ("0 3 0 0 0 0 0 0 0 0 1. 92 300 0000002", "[phone-A]. [phone-B]"),
        ("0 3 0 0 0 0 0 0 0 0 1. 2026-12-18", "[phone-A]. 2026-12-18"),
        ("0 3 0 0 0 0 0 0 0 0 1. 18.12.2026", "[phone-A]. 18.12.2026"),
        ("0 3 0 0 0 0 0 0 0 0 1, 150-200 rupees", "[phone-A], 150-200 rupees"),
        ("+92 300 0000001 1450 650 250", "[phone-A] 1450 650 250"),
        ("03000000001 40-45 minutes", "[phone-A] 40-45 minutes"),
        ("Call (0 3 0 0 0 0 0 0 0 0 1 now.", "Call [phone-A] now."),
        ("It is 0300.0000001, please.", "It is [phone-A], please."),
        ("0300 0000001 and 0300 0000002", "[phone-A] and [phone-B]"),
    ],
)
def test_what_comes_after_a_number_stays(call_data, text, after):
    assert text_after(call_data, text) == after


# Known holes of the phone patterns (specs/002-trusted-core/research.md, "Re-check"), written down so that a change
# which closes one shows here. Two numbers side by side: a pattern takes as many digits as a phone number can have and
# runs into the next one. A number in figures takes a short number after it. Some writings are not seen at all.
# Milestone 2's known holes (README "It is a net with holes"), closed in Milestone 9 by the project's country.
# Changed (reason): each case now says its country (redact.region); without one they stay as 0.2.0 stored them. The
# Dubai pair was made up and is no valid number there; it is written as a real Dubai number now.
CLOSED_HOLES = [
    ("0300 1234567 0301 7654321", "PK", "[phone-A] [phone-B]"),
    ("0300-1234567. 0301-7654321.", "PK", "[phone-A]. [phone-B]."),
    ("0300 000 0001-0300 0000002", "PK", "[phone-A]-[phone-B]"),
    ("04 345 6789 04 345 6780", "AE", "[phone-A] [phone-B]"),
    (
        "oh three double zero one two three four five six seven oh three double zero one two three four five six eight",
        "PK",
        "[phone-A] [phone-B]",
    ),
    ("0300 0000001 (415) 555-0101", "PK", "[phone-A] [phone-B]"),
    ("Call 415 555 0132.", "US", "Call [phone-A]."),
    ("Call 138 0000 0000.", "CN", "Call [phone-A]."),
]


# Changed (reason): after the second review (2026-12-27) the plan only ever adds to what 0.2.0 replaces, so an amount
# 0.2.0 took with a number stays taken: replaced too much, never too little. A time or a date is not (Milestone 19).
STILL_HOLES = [
    ("0300 0000001 150 rupees", "PK", "[phone-A] 150 rupees"),
]


@pytest.mark.parametrize(("text", "region", "after"), STILL_HOLES)
@pytest.mark.xfail(strict=True, reason="what 0.2.0 replaced stays replaced; README 'It is a net with holes'")
def test_a_known_hole_that_replaces_too_much(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(("text", "region", "after"), CLOSED_HOLES)
def test_a_hole_of_0_2_0_is_closed_by_the_projects_country(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


# Milestone 19: a time or a date right after a number is no part of it (two holes of 0.2.0, closed).
@pytest.mark.parametrize("region", [None, "PK"])
@pytest.mark.parametrize(
    ("text", "after"),
    [
        ("0300 0000001 22:00", "[phone-A] 22:00"),
        ("0300-0000001. 2026-12-18", "[phone-A]. 2026-12-18"),
        ("Call 0300 1234567 9:30 pm.", "Call [phone-A] 9:30 pm."),
        ("0300 1234567 9:30 or 0301 7654321 2026-01-05", "[phone-A] 9:30 or [phone-B] 2026-01-05"),
    ],
)
def test_a_time_or_a_date_right_after_a_number_stays(call_data, text, after, region):
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "after"),
    [
        ("0300 0000001-22:00", "[phone-A]:00"),  # joined to the number with no space: as 0.9.0
        ("0300 000 22:00", "[phone-A]:00"),  # the digits before it are no phone number by themselves: as 0.9.0
        ("0300 0000001.22:00", "[phone-A]:00"),  # a full stop with no space: no sentence ends there; as 0.9.0
        # From the review: no clock time or date, or too few digits before it to be a whole number.
        ("0300 0000001 25:00", "[phone-A]:00"),
        ("0300 0000001 123:45", "[phone-A]:45"),
        ("0300 0000001 22:005", "[phone-A]:005"),
        ("0300 0000001 2026-13-01", "[phone-A]-13-01"),
        ("0300 0000001 1234-5678", "[phone-A]-5678"),
        ("0300 12345 12:30", "[phone-A]:30"),
    ],
)
def test_a_time_that_cannot_be_told_from_the_number_is_taken_as_before(call_data, text, after):
    assert text_after(call_data, text) == after


@pytest.mark.parametrize("text", ["0300 12345 12:30", "0 3 0 0 1 2 3 4 5 6 7:30"])
def test_with_a_country_a_time_after_digits_that_are_no_valid_number_is_taken_as_before(call_data, text):
    # The time's first digit could be the number's last (the review): with a country, only a valid number is cut.
    assert text_after(call_data, text, region="PK") == "[phone-A]:30"


@pytest.mark.parametrize("space", ["\u00a0", "\r\n", "\u2003"])
def test_a_time_after_any_space_stays(call_data, space):
    assert text_after(call_data, f"0300 0000001{space}22:00") == f"[phone-A]{space}22:00"


UUID = "729e9f94-099b-4703-8ca7-7bc37f49b098"


# Milestone 20: 0.2.0's pattern found "a number" inside a hexadecimal id (found testing 0.10.0 on ai-receptionist).
@pytest.mark.parametrize("region", [None, "PK"])
@pytest.mark.parametrize(
    "text",
    [
        "Order 729e9f94-099b-4703-8ca7-7bc37f49b098-20261223-174135 is ready.",
        "id 68148178-5c0a-3a29-8d71-26fba9756090 ok",
    ],
)
def test_digits_inside_a_long_hexadecimal_id_stay(call_data, text, region):
    assert text_after(call_data, text, region=region) == text


def test_a_call_id_that_is_a_hexadecimal_id_is_not_warned_about():
    assert not has_phone("call-729e9f94-099b-4703-8ca7-7bc37f49b098-20261223-174135")


@pytest.mark.parametrize(
    ("text", "after"),
    [
        ("tel:03001234567", "tel:[phone-A]"),
        ("No.03001234567 please", "No.[phone-A] please"),
        ("Bed03001234567", "Bed[phone-A]"),  # letters a-f, but no long id
        ("ref ab12 03001234567", "ref ab12 [phone-A]"),
        ("id deadbeef-0300 1234567", "id deadbeef-[phone-A]"),  # too short to be such an id
        ("a3f0c2e1b098765a-0300 1234567", "a3f0c2e1b098765a-[phone-A]"),  # after a dash, not glued to a letter
        ("g0300123456789abcdef", "g[phone-A]abcdef"),  # "g" is no hexadecimal letter
    ],
)
def test_a_number_after_letters_that_are_no_long_id_is_replaced_as_before(call_data, text, after):
    assert text_after(call_data, text) == after


def test_a_list_of_times_stays_replaced_on_purpose(call_data):
    """No valid number of the country, but so is a foreign number written without its country code: a doubt is
    replaced (Milestone 9's spec, decided 2026-12-27)."""
    text = "The slots are 09 00 10 00 11 00."
    assert text_after(call_data, text, region="PK") == text_after(call_data, text) != text


@pytest.mark.parametrize(
    "number",
    [
        "+44 20 7946 0958",
        "0044 20 7946 0958",
        "+1 415 555 0101",
        "+971 50 000 0001",
        "+86 138 0000 0001",
        "+91 90000 00001",
        "+880 1700 000001",
        "+61 4 0000 0001",
        "0092 300 0000001",
    ],
)
def test_a_number_grouped_the_way_its_country_writes_it_is_replaced_whole(call_data, number):
    assert text_after(call_data, f"It is {number}, please.") == "It is [phone-A], please."


# Found by the randomised check (Milestone 34): with "00" for "+", a number of 15 digits (the most there are) is 17
# figures, past what the patterns took; its last group stayed.
@pytest.mark.parametrize("region", [None, "DE", "PK"])
@pytest.mark.parametrize("number", ["0049 39000 1234567", "0049 39000 1234567 2"])
def test_a_longest_number_written_with_00_is_replaced_as_with_a_plus(call_data, number, region):
    plus = "+" + number[2:]
    expected = text_after(call_data, f"Call {plus} please.", region=region)
    assert expected == "Call [phone-A] please."
    assert text_after(call_data, f"Call {number} please.", region=region) == expected


# --- Milestone 9: the project's country (redact.region)


@pytest.mark.parametrize(("given", "kept"), [("PK", "PK"), ("pk", "PK"), ("US", "US"), (None, None)])
def test_a_region_is_a_known_country_code(given, kept):
    assert parse(Redaction, {"region": given} if given else {}).region == kept


@pytest.mark.parametrize("given", ["XX", "Pakistan", "", "P1"])
def test_an_unknown_region_is_refused_when_the_configuration_is_read(given):
    with pytest.raises(SchemaError, match="region"):
        parse(Redaction, {"region": given})


@pytest.mark.parametrize(
    "number",
    [
        "0300-1234567",
        "03001234567",
        "+92 300 1234567",
        "92 300 1234567",
        "300 1234567",
        "(415) 555-2671",
        "0 3 0 0, 1 2 3 4 5 6 7",
        "oh three double zero one two three four five six seven",
        "020 7946 0958",
        "1-800-555-1234",
        "+44 20 7946 0958",
        "+1 415 555 0101",
    ],
)
def test_with_a_country_every_number_replaced_today_still_is(call_data, number):
    assert text_after(call_data, f"It is {number}, please.", region="PK") == "It is [phone-A], please."


@pytest.mark.parametrize(
    "text",
    [
        "The total is 1,750 rupees.",
        "Karahi 1450 650 250 and 250.",
        "One is 1450, 650, 250, 250.",
        "1,50,000 rupees or 1500000.",
        "Deliver by 22:00 on 2026-12-18 15:44.",
        "It takes 40-45 minutes, 2 biryani.",
        "Fee 0, tax 0, total 1450.",
    ],
)
def test_with_a_country_prices_and_times_stay(call_data, text):
    assert text_after(call_data, text, region="PK") == text


def test_without_a_country_numbers_with_a_country_code_are_cut_where_they_end(call_data):
    assert text_after(call_data, "+92 300 1234567 +92 301 7654321") == "[phone-A] [phone-B]"


def test_the_same_number_keeps_its_label_however_it_is_written(call_data):
    text = "0300 1234567 0301 7654321, or +92 300 1234567"
    assert text_after(call_data, text, region="PK") == "[phone-A] [phone-B], or [phone-A]"


def test_a_long_run_of_digits_is_cut_quickly(call_data):
    import time

    started = time.perf_counter()
    text_after(call_data, " ".join(["0300 1234567"] * 300 + ["1"] * 500), region="PK")
    assert time.perf_counter() - started < 5


# Measured on order-agent's saved texts (T005): ids lost digits, and a number read with zeros to spare left some.
@pytest.mark.parametrize(
    "text",
    [
        "15809ba8-5765-5086-93e0-d39e169e203b",
        "7fde7cee-e94d-4b37-b9c6-538894303b3a",
        "cebae1f0-6ecf-5642-8002-2d48b87b068b",
        "House 12, Street 4, F7 slash 2",
    ],
)
def test_with_a_country_ids_and_addresses_keep_their_digits(call_data, text):
    assert text_after(call_data, text, region="PK") == text


@pytest.mark.parametrize(
    "spoken",
    [
        "zero three zero zero zero zero zero zero zero zero zero zero zero zero",
        "zero three zero zero zero zero zero zero zero zero zero zero zero zero zero",
        "0 3 0 0 1 2 3 4 5 6 7 8 9",
    ],
)
def test_digits_read_one_by_one_next_to_a_number_go_with_it(call_data, spoken):
    assert text_after(call_data, f"My number is {spoken} thanks", region="PK") == "My number is [phone-A] thanks"


def test_a_number_written_like_an_amount_is_left_as_0_2_0_left_it(call_data):
    """'3,000,000,000' is 300 0000000 written as an amount; so is a list of amounts. Changed (reason): the second
    review (2026-12-27) found lists of amounts labelled; a new number must be written as its country writes it."""
    text = "My callback number is 3,000,000,000."
    assert text_after(call_data, text, region="PK") == text_after(call_data, text) == text


# --- The independent review of Milestone 9 (2026-12-27): its cases, and checks over many made-up texts


@pytest.mark.parametrize(
    "text",
    [
        "prices: [0.05, 0.15, 0.20, 0.25, 0.30]",
        "0.05 0.15 0.20 0.25 0.30 0.35",
        "Scores 0.055715, -0.798598, -0.131656, 0.2",
    ],
)
def test_without_a_country_decimals_are_not_numbers_with_an_international_prefix(call_data, text):
    assert text_after(call_data, text) == text


def test_without_a_country_a_date_after_a_number_stays(call_data):
    # Changed in Milestone 19: 0.2.0 took the date's year with the number ("[phone-A]-07-19"); the date now stays.
    assert text_after(call_data, "031 00690344 2026-07-19") == "[phone-A] 2026-07-19"


@pytest.mark.parametrize(
    ("text", "gone"),
    [
        ("My number is 0300 0312345 1500 rupees", ["0300", "0312345"]),
        ("My number is 0300 0312345, 1500 rupees total", ["0300", "0312345"]),
        ("0321 0345678 2500", ["0321", "0345678"]),
        ("042 0300123 4567", ["042", "0300123"]),
        ("Call (415) 555-0132 250 rupees", ["415", "0132"]),
        ("Call 0412 345 678 1500 rupees", ["0412", "678"]),
        ("zero three zero zero zero three one two three four five, 01 30 pm", ["zero", "three"]),
    ],
)
def test_with_a_country_no_part_of_a_number_is_left(call_data, text, gone):
    after = text_after(call_data, text, region="PK")
    assert not [part for part in gone if part in after], after


@pytest.mark.parametrize(
    ("text", "region"),
    [
        ("Ready in 30-35, 40-45, 50-55 minutes", "PK"),
        ("Ready in 30-35, 40-45, 50-55 minutes", "US"),
        ("Sizes 497 869 883 559 649 765", "PK"),
        ("Totals 2511, 1460, 917, 6713, 5121", "PK"),
        ("Open 2026-07-05 2026-08-13 2026-09-16", "PK"),
    ],
)
def test_with_a_country_lists_of_amounts_ranges_and_dates_stay(call_data, text, region):
    assert text_after(call_data, text, region=region) == text


@pytest.mark.parametrize(
    "text",
    [
        "0300 1234567 two biryani and one naan",
        "0300 1234567, 2 biryani",
        "0300 1234567. 2 biryani",
        "Table for two 0300 1234567",
        "1/2 0300 1234567",
        "0300 1234567 +150",
        "9. 03005221169",
    ],
)
def test_with_a_country_quantities_next_to_a_number_are_no_worse_than_before(call_data, text):
    assert text_after(call_data, text, region="PK") == text_after(call_data, text)


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Call (268) 464-1234 22:00 rupees", "22:00"),
        ("zero three zero three three zero three four two five nine, 01:30", "01:30"),
    ],
)
def test_with_a_country_a_time_after_a_number_is_kept_whole(call_data, text, kept):
    assert kept in text_after(call_data, text, region="PK")


def test_with_a_country_one_number_keeps_one_label(call_data):
    after = text_after(call_data, "Number 0300 1234567, 2. Later 0300 1234567.", region="PK")
    assert "[phone-B]" not in after and after.count("[phone-A]") == 2


# Milestone 12: a number whose own digits are fewer than ten got one label at home and another with its country code.
FIVE_WAYS = [
    ("FR", ["+33 6 12 34 56 78", "06 12 34 56 78", "0033 6 12 34 56 78", "33 6 12 34 56 78", "+33 (0)6 12 34 56 78"]),
    ("DE", ["+49 30 1234567", "030 1234567", "0049 30 1234567", "49 30 1234567", "+49 (0)30 1234567"]),
    ("SE", ["+46 8 123 456 78", "08-123 456 78", "0046 8 123 456 78", "46 8 123 456 78", "+46 (0)8 123 456 78"]),
    ("CH", ["+41 44 668 18 00", "044 668 18 00", "0041 44 668 18 00", "41 44 668 18 00", "+41 (0)44 668 18 00"]),
    ("HU", ["+36 1 234 5678", "06 1 234 5678", "0036 1 234 5678", "36 1 234 5678"]),
]


@pytest.mark.parametrize(("region", "ways"), FIVE_WAYS)
def test_with_a_country_one_number_written_any_way_has_one_label(call_data, region, ways):
    assert text_after(call_data, " or ".join(ways), region=region) == " or ".join(["[phone-A]"] * len(ways))


def test_a_number_joined_to_an_earlier_one_does_not_use_up_a_letter(call_data):
    text = "06 12 34 56 78 or +33 6 12 34 56 78 or 07 98 76 54 32"
    assert text_after(call_data, text, region="FR") == "[phone-A] or [phone-A] or [phone-B]"


def test_with_a_country_a_number_keeps_its_label_through_the_whole_call(call_data):
    call_data["events"][0]["text"] = "So that is 06 12 34 56 78?"
    call_data["events"][4]["text"] = "Yes, +33 6 12 34 56 78."
    call_data["events"][5]["arguments"] = {"phone": "0033612345678", "minutes": 45}
    clean, _ = redact(parse(CallRecord, call_data), parse(Redaction, {"region": "FR"}))
    assert clean.events[0].text == "So that is [phone-A]?"
    assert clean.events[4].text == "Yes, [phone-A]."
    assert clean.events[5].arguments == {"phone": "[phone-A]", "minutes": 45}


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("+33 6 12 34 56 78 or 06 12 34 56 79", "FR", "[phone-A] or [phone-B]"),  # two numbers
        ("+41 21 234 56 78 or +39 02 1234 5678", None, "[phone-A] or [phone-B]"),  # no leading 0 dropped
        ("+33 6 12 34 56 7 or 06 12 34 56 7", "FR", "[phone-A] or [phone-B]"),  # not valid: keyed as written
        ("+33 6 12 34 56 78 or 06 12 34 56 78", None, "[phone-A] or [phone-B]"),  # a home number needs the country
    ],
)
def test_numbers_that_are_not_known_to_be_one_keep_two_labels(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "region"),
    [
        ("+33 (0)6 12 34 56 78 or 06 12 34 56 78", None),  # the same last ten digits as written
        ("+33 (0)6 12 34 56 78 or 06 12 34 56 78", "FR"),
        ("+46701234567 or 46701234567", None),
        ("+46701234567 or 46701234567", "PK"),
    ],
)
def test_numbers_that_shared_a_label_in_0_4_0_still_do(call_data, text, region):
    assert text_after(call_data, text, region=region) == "[phone-A] or [phone-A]"


def test_a_number_that_meets_two_labels_takes_the_one_of_its_digits_as_written(call_data):
    # Without a country "06..." and "+33 6..." are two labels; "+33 (0)6..." has the digits of the first as written
    # and is the second as a number. It takes the first, and the second keeps its own (0.4.0 gives A, B, A, B).
    text = "06 12 34 56 78 or +33 6 12 34 56 78 or +33 (0)6 12 34 56 78 or +33 6 12 34 56 78"
    assert text_after(call_data, text) == "[phone-A] or [phone-B] or [phone-A] or [phone-B]"


def test_a_number_that_takes_a_label_by_its_country_code_passes_on_its_digits_as_written(call_data):
    # "+33 (0)6..." takes the first label as a number; "06..." shared a label with it in 0.4.0, by the digits as
    # written, so it must take the same one (the review: remembering keys only for a new label split them).
    text = "+33 6 12 34 56 78 or +33 (0)6 12 34 56 78 or 06 12 34 56 78"
    assert text_after(call_data, text) == "[phone-A] or [phone-A] or [phone-A]"


def test_a_home_number_meets_its_country_code_form_that_is_read_only_as_digits(call_data):
    # "62 812-345-678" is keyed by its last ten digits; the home form's key is cut to ten digits to meet it (the review:
    # a key of the whole international number gave two labels).
    assert text_after(call_data, "62 812-345-678 or 0812-345-678", region="ID") == "[phone-A] or [phone-A]"


@pytest.mark.parametrize(
    "spoken",
    [
        "zero six one two three four five six seven eight",
        "\uff10\uff16\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18",
    ],
)
def test_with_a_country_a_number_in_words_or_wide_figures_has_the_label_of_its_international_form(call_data, spoken):
    assert text_after(call_data, f"{spoken} or +33 6 12 34 56 78", region="FR") == "[phone-A] or [phone-A]"


# Milestone 13: phone numbers in every Unicode digit script, read as the digits they stand for.
DIGIT_ZEROS = sorted(
    {c - unicodedata.digit(chr(c)) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)) == "Nd"}
)


def in_script(text, zero):
    return "".join(chr(zero + int(c)) if "0" <= c <= "9" else c for c in text)


def as_ascii(text):
    return "".join(str(unicodedata.digit(c)) if unicodedata.category(c) == "Nd" else c for c in text)


def test_unicode_has_at_least_sixty_eight_digit_scripts():
    # Changed from "exactly 68": Python 3.14's Unicode 16 has 76, and those are read too (the review).
    assert len(DIGIT_ZEROS) >= 68


@pytest.mark.parametrize("zero", DIGIT_ZEROS, ids=hex)
def test_a_number_in_any_digit_script_is_replaced(call_data, zero):
    assert text_after(call_data, f"Mine is {in_script('0300 1234567', zero)}.") == "Mine is [phone-A]."
    text = f"Call {in_script('+92 300 1234567', zero)} or {in_script('03001234567 0301 7654321', zero)}"
    assert text_after(call_data, text, region="PK") == "Call [phone-A] or [phone-A] [phone-B]"


def test_a_number_in_another_script_has_the_label_of_its_ascii_form(call_data):
    text = "\u0966\u0969\u0966\u0966 \u0967\u0968\u0969\u096a\u096b\u096c\u096d or 0300 1234567"
    assert text_after(call_data, text) == "[phone-A] or [phone-A]"


@pytest.mark.parametrize("zero", [0x966, 0x9E6, 0xE50, 0xBE6, 0x1E950, 0x1D7CE], ids=hex)
@pytest.mark.parametrize("region", [None, "PK", "IN"])
@pytest.mark.parametrize(
    "text",
    [
        "It is 1,750 rupees at 8:30 on 2026-12-29, 45 minutes, table 12.",
        "Totals 510 743 796 841 584, call 0300 1234567 or +91 98765 43210.",
        "Mine is zero three 0 0 1 2 3 4 5 6 7, order 1234 of 2.5 kg.",
    ],
)
def test_a_text_in_another_script_is_redacted_as_its_ascii_form(call_data, zero, region, text):
    expected = text_after(call_data, text, region=region)
    assert text_after(call_data, in_script(text, zero), region=region) == in_script(expected, zero)


def test_what_0_5_0_replaced_in_another_script_stays_replaced(call_data):
    # In ASCII "3,523" stays next to the numbers; 0.5.0, reading Lao digits differently, took it with them. Its
    # replacements are kept (only ever adds), and the numbers it left ("67 89") are now replaced too (the sweep).
    text = in_script("+49 30 123456 3,523 01 23 45 67 89 oh +66212345678", 0xED0)
    after = text_after(call_data, text, region="US")
    assert not any(unicodedata.category(c) == "Nd" for c in after), after


def test_two_numbers_in_another_script_keep_a_label_each(call_data):
    devanagari = in_script("0300 1234567 0301 7654321", 0x966)
    assert text_after(call_data, devanagari, region="PK") == "[phone-A] [phone-B]"


def test_0_5_0_reading_that_adds_no_digit_does_not_join_two_labels(call_data):
    # 0.5.0's reading of this text found one stretch over both numbers; it covers no digit more, so the two labels of
    # the ASCII form stay (the review).
    assert text_after(call_data, "\u0f20 3456789030012 3 4 5 6 7 4 9-8", region="CN") == "[phone-A] [phone-B]"


def test_where_0_5_0_reading_adds_digits_the_other_numbers_keep_a_label_each(call_data):
    # In Myanmar digits 0.5.0's reading takes "3,523" with the numbers around it; the numbers elsewhere in the text are
    # still cut into one label each (the review: one label for every stretch went untested).
    text = "+92 300 1234567 0301 7654321 +49 30 123456 3,523 01 23 45 67 89 +92 300 1234567 0301 7654321 0300 1234567"
    after = text_after(call_data, in_script(text, 0x1040), region="DE")
    assert after == "[phone-A] [phone-B] [phone-C] [phone-A] [phone-B] [phone-A]"


def test_many_numbers_in_another_script_are_quick(call_data):
    import time

    text = " ".join(["\u0966\u0969\u0966\u0966\u0967\u0968\u0969\u096a\u096b\u096c\u096d"] * 16000)
    started = time.perf_counter()
    after = text_after(call_data, text, region="PK")
    assert time.perf_counter() - started < 5
    assert after.count("[phone-A]") == 16000


def test_a_number_written_in_mixed_scripts_is_replaced(call_data):
    assert text_after(call_data, "Mine is \u09660\u0e510 1\u09e823\u0be94567.") == "Mine is [phone-A]."


def test_digits_that_are_not_decimal_digits_stay(call_data):
    superscript = "\u2070\u00b3\u2070\u2070 \u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077"
    text = f"Call {superscript} or \u2460\u2461\u2462\u2463\u2464\u2465\u2466\u2467\u2468\u2469"
    assert text_after(call_data, text) == text


def test_a_call_id_with_a_number_in_another_script_is_warned_about():
    assert has_phone("room_\u0966\u0969\u0966\u0966_\u0967\u0968\u0969\u096a\u096b\u096c\u096d")


def test_random_texts_in_random_scripts_lose_at_least_what_their_ascii_form_loses(call_data):
    # Changed from "exactly as their ASCII form": what 0.5.0 replaced reading a script differently is also kept
    # replaced (FR-003), so a mixed text can lose more than its ASCII form, never less.
    import random

    rng = random.Random(13)
    pieces = ["0300 1234567", "+92 301 7654321", "1,750", "8:30", "2026-12-29", "12", "zero three", "rupees", "and"]
    for _ in range(300):
        text = " ".join(rng.choice(pieces) for _ in range(rng.randint(2, 7)))
        mixed = "".join(chr(rng.choice(DIGIT_ZEROS) + int(c)) if "0" <= c <= "9" else c for c in text)
        region = rng.choice([None, "PK"])
        after, ascii_after = (
            as_ascii(text_after(call_data, mixed, region=region)),
            text_after(call_data, text, region=region),
        )
        left = iter(re.sub(r"\D", "", ascii_after))
        assert all(d in left for d in re.sub(r"\D", "", after)), (text, after, ascii_after)


# Milestone 14: a home number written without its trunk prefix (the 0), when it is all of its run of digits.
WITHOUT_THE_0 = [
    ("IN", "98765 43210"),
    ("IN", "9876543210"),
    ("IN", "81234 56789"),
    ("PK", "3001234567"),
    ("GB", "7400 123456"),
    ("NG", "802 123 4567"),
    ("NG", "8021234567"),
    ("TR", "501 234 56 78"),
]


@pytest.mark.parametrize(("region", "number"), WITHOUT_THE_0)
def test_with_a_country_a_number_written_without_its_0_is_replaced(call_data, region, number):
    assert text_after(call_data, f"My number is {number}, thanks.", region=region) == "My number is [phone-A], thanks."


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("My number is 9876543210. One more thing", "IN", "My number is [phone-A]. One more thing"),
        ("Call 7400 123456. Two pizzas.", "GB", "Call [phone-A]. Two pizzas."),
        ("Call 7400 123456 - two pizzas.", "GB", "Call [phone-A] - two pizzas."),
        ("Call 98765 43210 o.k.", "IN", "Call [phone-A] o.k."),
        ("Call 1 234 5678 please", "HU", "Call [phone-A] please"),  # eight digits: at the floor
    ],
)
def test_a_number_without_its_0_next_to_words_is_replaced(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


def test_a_number_without_its_0_has_the_label_of_its_other_writings(call_data):
    text = "98765 43210 or 9876543210 or +91 98765 43210 or 098765 43210"
    assert text_after(call_data, text, region="IN") == "[phone-A] or [phone-A] or [phone-A] or [phone-A]"


def test_an_agent_reading_back_ten_digits_has_them_replaced(call_data):
    text = "We'll call you back at 3001234567. Have a great day!"
    assert text_after(call_data, text, region="PK") == "We'll call you back at [phone-A]. Have a great day!"


@pytest.mark.parametrize(
    ("text", "region"),
    [
        ("Totals 39714 61161 89684 51993", "IN"),  # a list: nothing is carved out of it
        ("98765 43210 2 pizzas", "IN"),  # next to other digits: left, as before
        ("987 654 3210", "IN"),  # not grouped as India groups it
        ("My number is 9876543210", None),  # no country: as before
        ("My number is 3001234567", None),
        ("30498 rupees, 82 items", "DE"),  # a valid German number without its 0, but too short to be taken so
        ("Room 8123456", "SE"),
        # From the review: a number word after a sentence end joins the run; it neither skips the checks nor is eaten.
        ("The total is 4803493. One more thing", "DE"),
        ("Totals 43445 2571. One more thing", "IN"),
        ("Room 8123456. One guest", "SE"),
        # A decimal, a dotted amount and a date are no number without its 0.
        ("Total 98765.43210 rupees", "IN"),
        ("Total 54.827.836 lek", "AL"),
        ("on 20241229 we", "DE"),
        ("on 29122024 we", "DE"),
        # In one block only from ten digits: an amount of eight or nine is as likely (19% of them were taken in 97
        # countries; the review), and short numbers are written grouped.
        ("Total 532491959 please", "AE"),
        ("Total 612345678 please", "FR"),
    ],
)
def test_a_number_without_its_0_is_left_where_it_cannot_be_told_from_other_digits(call_data, text, region):
    assert text_after(call_data, text, region=region) == text


def test_with_a_country_forty_thousand_digits_are_quick(call_data):
    import time

    started = time.perf_counter()
    text_after(call_data, " ".join("7" * 40000), region="PK")
    text_after(call_data, " ".join(["+1"] * 10000), region="PK")
    assert time.perf_counter() - started < 5


def test_with_a_country_random_numbers_next_to_amounts_leave_nothing(call_data):
    import random

    rng = random.Random(9)
    for _ in range(400):
        number = f"03{rng.randint(0, 4)}{rng.randint(0, 9)} {rng.randint(0, 9999999):07d}"
        after_text = rng.choice(
            [
                f"{rng.randint(10, 9999)} rupees",
                f"{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}",
                f"{rng.randint(100, 9999)}",
                "please",
            ]
        )
        after = text_after(call_data, f"My number is {number} {after_text}", region="PK")
        assert number.split()[0] not in after and number.split()[1] not in after, (number, after_text, after)


def test_with_a_country_random_lists_of_amounts_ranges_and_dates_stay(call_data):
    import random

    rng = random.Random(9)
    for _ in range(300):
        kind = rng.randint(0, 2)
        if kind == 0:
            text = " ".join(str(rng.randint(100, 9999)) for _ in range(rng.randint(3, 6)))
        elif kind == 1:
            text = ", ".join(f"{a}-{a + 5}" for a in (rng.randint(10, 90) for _ in range(rng.randint(3, 5))))
        else:
            text = " ".join(f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}" for _ in range(3))
        assert text_after(call_data, f"Totals {text} ok", region="PK") == text_after(call_data, f"Totals {text} ok")


# --- The second review (2026-12-27): numbers 0.2.0 removed and the redesign left; the plan only ever adds


@pytest.mark.parametrize(
    ("text", "region", "gone"),
    [
        ("Call +92 300 1234567, 0300 7654321", None, ["1234567", "7654321"]),
        ("+44 20 7946 0958 - 0300 1234567", None, ["7946", "1234567"]),
        ("+92 300 1234567 / 0321 7654321", None, ["1234567", "7654321"]),
        ("+43664123456. 0300 1234567", None, ["664123456", "1234567"]),
        ("(415) 555-0132 0300 1234567", "US", ["0132", "1234567"]),
        ("559 748 461 - +1 8965469504", "US", ["8965469504"]),
        ("5575, (310) 228-6877", "US", ["228", "6877"]),
        ("2026-04-12 0312-457-9090", "PK", ["457", "9090"]),
        ("Rs 150 +355 22 345 678", "US", ["345", "678"]),
    ],
)
def test_no_number_0_2_0_removed_is_left(call_data, text, region, gone):
    after = text_after(call_data, text, region=region)
    assert not [part for part in gone if part in after], after


@pytest.mark.parametrize(
    "text", ["qty 464 333 636", "totals 9222, 8937, 7076", "prices: [0.90, 0.42, 0.12]", "Sizes 497 869 883"]
)
def test_with_a_country_a_short_list_is_not_a_new_number(call_data, text):
    assert text_after(call_data, text, region="PK") == text_after(call_data, text)


def test_a_country_never_leaves_a_number_that_none_removes(call_data):
    import random

    rng = random.Random(27)
    writings = [
        lambda: f"03{rng.randint(0, 4)}{rng.randint(0, 9)} {rng.randint(0, 9999999):07d}",
        lambda: f"+92 3{rng.randint(0, 4)}{rng.randint(0, 9)} {rng.randint(0, 9999999):07d}",
        lambda: f"({rng.randint(201, 989)}) {rng.randint(200, 999)}-{rng.randint(0, 9999):04d}",
        lambda: f"+1 {rng.randint(201, 989)} {rng.randint(200, 999)} {rng.randint(0, 9999):04d}",
        lambda: f"+44 20 {rng.randint(1000, 9999)} {rng.randint(1000, 9999)}",
    ]
    joins = [" ", ", ", ". ", " - ", " / ", " and "]
    extras = ["", "150 rupees", "22:00", "2026-12-18", "two biryani", "5575,"]
    for _ in range(600):
        numbers = [rng.choice(writings)() for _ in range(rng.randint(1, 2))]
        text = f"{rng.choice(extras)} {rng.choice(joins).join(numbers)} {rng.choice(extras)}".strip()
        plain = text_after(call_data, text)
        for region in ("PK", "US"):
            after = text_after(call_data, text, region=region)
            for number in numbers:
                body = number.split()[-1].split("-")[-1]
                if body not in plain and body not in text.replace(number, ""):
                    assert body not in after, (region, text, plain, after)


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("+92 227396339 four rupees", None, "[phone-A] four rupees"),
        ("+92 616052230 one biryani", None, "[phone-A] one biryani"),
        ("+92 617069274, three", "PK", "[phone-A], three"),
        ("061-6185398, 6 rupees", "PK", "[phone-A], 6 rupees"),
        ("0412287210 two", "PK", "[phone-A] two"),
        ("031 - 00628096 2026-05-01", "PK", "[phone-A] 2026-05-01"),  # Milestone 19: the date stays (was "-05-01")
    ],
)
def test_a_number_does_not_run_on_past_the_patterns_into_a_quantity(call_data, text, region, after):
    """A valid number may go on past what 0.2.0 matched only by a number's worth of digits (4 or more): the second of
    two numbers in a row, not "four" or "6" (the second review's sweeps). ``after`` is 0.2.0's output."""
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("(500) 234-5678 2026-12-18", "PK", "[phone-A] 2026-12-18"),
        ("(800) 212-3456 2026-12-18", "PK", "[phone-A] 2026-12-18"),
    ],
)
def test_a_number_starts_where_the_patterns_match_starts_or_another_number_ends(call_data, text, region, after):
    """A valid "number" from the middle of a match ("5678 2026 12") is no number of the call (the second review's
    sweep of every country's example numbers). ``after`` is 0.2.0's output."""
    assert text_after(call_data, text, region=region) == after


# --- The third review (2026-12-28): a number ran on past the patterns into a 4-digit amount, a year or a date


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("+43664123456 1500 rupees", None, "[phone-A] 1500 rupees"),
        ("+49 30 3653784, 2026-03-24 ok", None, "[phone-A], 2026-03-24 ok"),
        ("Ich bin 030 12345678, 1500 Euro", "DE", "Ich bin [phone-A], 1500 Euro"),
    ],
)
def test_only_the_second_of_two_numbers_runs_on_past_the_patterns(call_data, text, region, after):
    """``after`` is 0.2.0's output: a number that starts where the patterns' match starts ends inside it."""
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize("text", ["030 6598092. 2026-09-08 ok", "+49 30 1234567 2026-12-18"])
def test_a_date_is_never_a_number(call_data, text):
    assert text_after(call_data, text, region="DE") == text_after(call_data, text)


# --- Milestone 10 (2026-12-28): a number only the country's plan finds, with other digits next to it


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("call me at 1 415 555 0132", "US", "call me at [phone-A]"),
        ("1 415 555 0132", "US", "[phone-A]"),
        ("table 12 415 555 0132", "US", "table 12 [phone-A]"),
        ("room 5 415 555 0132 please", "US", "room 5 [phone-A] please"),
        ("415 555 0132 2 pizzas", "US", "[phone-A] 2 pizzas"),
        ("415 555 0132 12", "US", "[phone-A] 12"),
        ("2 4155550132", "US", "2 [phone-A]"),
        ("3 138 0000 0000", "CN", "3 [phone-A]"),
        ("2 01 234567", "AT", "2 [phone-A]"),
        ("92 300 1234567", "PK", "[phone-A]"),
    ],
)
def test_a_countrys_number_is_replaced_whatever_stands_next_to_it(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "region"),
    [
        ("415 555 0132 415 555 0199", "US"),
        ("1 415 555 0132 1 415 555 0199", "US"),
        ("138 0000 0000 139 1234 5678", "CN"),
    ],
)
def test_two_of_a_countrys_numbers_back_to_back_get_two_labels(call_data, text, region):
    assert text_after(call_data, text, region=region) == "[phone-A] [phone-B]"


def test_a_number_with_commas_inside_is_left_to_0_2_0(call_data):
    text = "Totals 415, 555, 0132 ok"
    assert text_after(call_data, text, region="US") == text_after(call_data, text)


def test_with_a_country_random_numbers_among_other_digits_leave_nothing(call_data):
    import random

    import phonenumbers

    rng = random.Random(10)
    for _ in range(400):
        number = f"{rng.randint(2, 9)}{rng.randint(0, 9)}{rng.randint(0, 9)} {rng.randint(2, 9)}{rng.randint(10, 99)}"
        number += f" {rng.randint(0, 9999):04d}"
        before = rng.choice(["", "1 ", f"{rng.randint(1, 99)} ", "table 7 "])
        after_text = rng.choice(["", f" {rng.randint(1, 9)} pizzas", f" {rng.randint(10, 99)}", " please"])
        text = f"Call {before}{number}{after_text}"
        if not phonenumbers.is_valid_number(phonenumbers.parse(number.replace(" ", ""), "US")):
            continue
        after = text_after(call_data, text, region="US")
        assert not [part for part in number.split() if part in after.split()], (text, after)


@pytest.mark.parametrize(
    ("text", "region", "found"),
    [
        ("call-415_555_0132", "US", True),
        ("call-415_555_0132", None, False),
        ("room-138-0000-0000", "CN", True),
        ("call-_923001234567_ab", None, True),
        ("call-2026-12-28_7", "US", False),
    ],
)
def test_the_call_id_check_sees_what_import_replaces(text, region, found):
    assert has_phone(text, region) is found


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("43 1280651744 150 rupees", "AT", "[phone-A] 150 rupees"),
        ("Call 3 pizzas, 43 1280651744 150 rupees", "AT", "Call 3 pizzas, [phone-A] 150 rupees"),
        ("43 660219197 2 pizzas", "AT", "[phone-A] 2 pizzas"),
        ("49 30 1234567 2 pizzas", "DE", "[phone-A] 2 pizzas"),
        ("Rs 150 43 667808715 2026-12-18", "AT", "Rs 150 [phone-A] 2026-12-18"),
    ],
)
def test_a_quantity_or_a_date_next_to_a_number_with_its_country_code_stays(call_data, text, region, after):
    """In a country whose numbers vary in length, "43 1280651744 150" is also one valid number: a number carved out
    of its run is grouped as its country groups it, so the 150 is no group of it (the sweep, 2026-12-28)."""
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "region"),
    [("Totals 290 15 875 885 179 588 ok", "US"), ("Totals 480 140 98 740 517 4 483 489 ok", "US")],
)
def test_a_list_not_grouped_like_a_number_stays(call_data, text, region):
    assert text_after(call_data, text, region=region) == text


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("five five 2026-05-28", "IT", "[phone-A]"),
        ("two and rupees oh 55340 five 2026-11-09", "DE", "two and rupees [phone-A]"),
        ("double double one 2026-06-26", "BR", "double [phone-A]"),
    ],
)
def test_a_whole_run_milestone_9_took_stays_taken_dates_and_all(call_data, text, region, after):
    """``after`` is Milestone 9's output (63250ec): "a date is never a number" holds only for a number carved out of
    a longer run, or these would be given back (the add-only sweep, 2026-12-28)."""
    assert text_after(call_data, text, region=region) == after


@pytest.mark.xfail(strict=True, reason="README: a number grouped oddly with other digits next to it is still left")
def test_a_number_grouped_oddly_next_to_other_digits_is_a_known_hole(call_data):
    assert "0132" not in text_after(call_data, "table 12 4155 55 0132", region="US")


# --- Milestone 10's review (2026-12-28)


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("numero (3123 456789)", "IT", "numero [phone-A])"),
        ("(138 00000000)", "CN", "[phone-A])"),
        ("(4155 550132)", "US", "[phone-A])"),
    ],
)
def test_a_whole_run_in_brackets_milestone_9_took_stays_taken(call_data, text, region, after):
    """``after`` is Milestone 9's output: the run ends with ")", the number with its last digits."""
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "region", "gone"),
    [
        ("order 8821 8123 4567", "SG", ["8123", "4567"]),
        ("ref 5123 9123 4567", "HK", ["9123", "4567"]),
        ("Rs 150 312 345", "AD", ["312", "345"]),
        ("order 0300 1234567 415 555 0132", "US", ["555", "0132"]),
        ("0612345678 2 06 12 34 36 70", "FR", ["34 36 70"]),
        ("+1 207 555 0123 2 (201) 555-0123", "US", ["555-0123"]),
    ],
)
def test_no_part_of_a_countrys_number_is_left_next_to_other_digits(call_data, text, region, gone):
    """An id before a number can also read as a number ("8821 8123"), and 0.2.0's match can swallow a second
    number's start: a doubt is replaced, the id with it."""
    after = text_after(call_data, text, region=region)
    assert not [part for part in gone if part in after], after


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("49 1512 3456789", "DE", "[phone-A]"),
        ("2 49 1512 3456789 thanks", "DE", "2 [phone-A] thanks"),
        ("62 812-345-678", "ID", "[phone-A]"),
        ("table 12 468123456", "SE", "table 12 [phone-A]"),
    ],
)
def test_a_country_code_is_seen_where_the_national_number_could_start_with_it(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


def test_a_plus_inside_a_carved_number_starts_another_number(call_data):
    assert text_after(call_data, "150 +376 312 345", region="AD") == "150 [phone-A]"


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("2026-10-09 one two one two three four five six seven eight", "GB", "2026-10-09 [phone-A]"),
        ("637 +376 712 345", "AD", "637 [phone-A]"),
        ("5552 46 8 12 34 56 and", "SE", "5552 [phone-A] and"),
    ],
)
def test_a_carved_number_cuts_no_date_and_starts_at_its_plus(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


def test_spoken_digits_next_to_figures_are_not_held_to_a_grouping(call_data):
    after = text_after(call_data, "-51 seven one two three four five", region="AD")
    assert not [word for word in ("seven", "three", "five") if word in after], after


def test_a_whole_run_with_a_plus_inside_milestone_9_took_stays_taken(call_data):
    """Milestone 9's output (63250ec); "+" starts another number only inside a carved one (the add-only sweep)."""
    assert text_after(call_data, "43151 +1714 two please", region="US") == "[phone-A] please"


# --- Milestone 10's second review (2026-12-28)


@pytest.mark.parametrize(
    ("text", "region", "gone"),
    [
        ("table 5 00.+44 20 7946 0958", "GB", ["7946", "0958"]),
        ("5 00.+3212345678", "BE", ["12345678"]),
        ("1.+44 20 7946 0958", None, ["7946", "0958"]),
        ("150,+44 20 7946 0958", None, ["7946", "0958"]),
    ],
)
def test_a_plus_starts_a_number_whatever_stands_before_it(call_data, text, region, gone):
    after = text_after(call_data, text, region=region)
    assert not [part for part in gone if part in after], after


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        ("call 34 41 23 45 38.07", "DK", "call [phone-A] 38.07"),
        ("Rs 150 6123-4567 and", "PA", "Rs 150 [phone-A] and"),
        ("order 4471 1800 111 2222 x", "GT", "order 4471 [phone-A] x"),
    ],
)
def test_a_neighbour_is_taken_with_a_number_only_when_the_cut_cannot_tell_them_apart(call_data, text, region, after):
    """Two readings covering as many digits ("8821 8123" and "8123 4567") are both taken; a shorter one sharing
    digits with the number, or one holding a decimal or a time, is a neighbour (the second review)."""
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    ("text", "region", "gone"),
    [
        ("+975 2 345 678 2 345 678", "BT", ["345", "678"]),
        ("six one two three four five six seven six one two three four five six seven two four", "SG", ["seven two"]),
    ],
)
def test_a_second_number_whose_start_the_patterns_took_is_taken_to_its_last_digit(call_data, text, region, gone):
    """It runs on past their match by any digits, not by four: it is a number grouped as its country groups it."""
    after = text_after(call_data, text, region=region)
    assert not [part for part in gone if part in after], after


def test_spoken_digits_after_a_country_code_are_read_as_one_number(call_data):
    spoken = " ".join(["one two three four five six seven eight nine zero"] * 2)
    text = f"2026-07-08 43 1 234567890 {spoken} 2026-05-02"
    assert text_after(call_data, text, region="AT") == "2026-07-08 [phone-A] 2026-05-02"


@pytest.mark.parametrize(
    ("text", "after"),
    [
        (f"{UUID} (11) 2345-6786", f"{UUID} [phone-A]"),
        (f"{UUID} 0121 234 5679", f"{UUID} [phone-A]"),
        (
            "call-9ccee1e0-c585-9423-7dd3-f7c40fa01442 (201) 555-0129 and",
            "call-9ccee1e0-c585-9423-7dd3-f7c40fa01442 [phone-A] and",
        ),
    ],
)
def test_a_number_right_after_a_hexadecimal_id_is_still_replaced(call_data, text, after):
    # The sweep: 0.2.0's match began inside the id and ran on into the number after it; leaving the whole match out
    # left the number. Only the id is left out.
    assert text_after(call_data, text) == after


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        # From the review: a number joined to an id by a dash or a slash was taken for part of the id, and given back.
        (f"key {UUID}-923001234567", "PK", f"key {UUID}-[phone-A]"),
        (f"x {UUID}-0300 1234567", None, f"x {UUID}-[phone-A]"),
        ("GET /calls/7bc37f49b098/03001234567", None, "GET /calls/7bc37f49b[phone-A]"),  # no id's shape: as 0.10.0
        # A second match in the same run of hex characters, and numbers glued to a few letters: as 0.10.0.
        ("498f75488524702309d418c72f0412 345 678", "AU", "498f[phone-A]d418c72f[phone-B]"),
        ("7bc37f49b098-20261223-ab-0300 1234567", "PK", "7bc37f49b[phone-A]-ab-[phone-B]"),
        ("decaf03001234567", None, "decaf[phone-A]"),
        ("ref:ab12cd0300-1234567", None, "ref:ab12cd[phone-A]"),
        ("order deadbeef0300-1234567", None, "order deadbeef[phone-A]"),
        # 32 hexadecimal digits with no dashes are no id: a number can be part of them (the second review: a number
        # glued to 22 hexadecimal digits makes 32). As 0.10.0.
        ("session a3f0c2e1b098765432104f2e9d1c0b7a", None, "session a3f0c2e1b[phone-A]f2e9d1c0b7a"),
        ("061234567801f55af349ce644f720089 id", None, "[phone-A]f55af349ce644f720089 id"),
    ],
)
def test_only_digits_inside_an_id_of_a_uuids_shape_are_given_back(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


def test_a_call_id_holding_a_phone_number_after_a_uuid_is_still_warned_about():
    assert has_phone(f"call-{UUID}-923001234567", "PK")


def test_a_uuid_at_the_end_of_a_longer_chain_of_hexadecimal_groups_is_no_id(call_data):
    # "ab12-" before it: the chain is no UUID's shape, so it stays as 0.10.0 left it.
    text = f"ab12-{UUID}-0300 1234567"
    assert text_after(call_data, text) == "ab12-729e9f94-099b-4703-8ca7-7bc37f49b[phone-A]"


@pytest.mark.parametrize(
    ("text", "after"),
    [
        ("f729e9f94-099b-4703-8ca7-7bc37f49b098-0300 1234567", "f729e9f94-099b-4703-8ca7-7bc37f49b[phone-A]"),
        ("x 729e9f94-099b-4703-8ca7-7bc37f49b0980 1234567", "x 729e9f94-099b-4703-8ca7-7bc37f49b[phone-A]"),
    ],
)
def test_a_uuid_with_more_hexadecimal_digits_glued_to_it_is_no_id(call_data, text, after):
    assert text_after(call_data, text) == after  # as 0.10.0


@pytest.mark.parametrize(
    ("text", "region", "after"),
    [
        # The second review: the date exception took any eight digits that read as a date, also a valid number.
        (f"Ref {UUID}-20120512 ok", "DK", f"Ref {UUID}-[phone-A] ok"),  # a Danish mobile number
        (f"Ref {UUID}-2012 0512 ok", None, f"Ref {UUID}-[phone-A] ok"),  # not one unbroken block
        (f"x {UUID}-202612231234 ok", None, f"x {UUID}-[phone-A] ok"),  # longer than a date
        # A number that completes a UUID's shape: its last group needs a letter (as 0.10.0).
        ("deadbeef-cafe-babe-f00d-923001234567", "PK", "deadbeef-cafe-babe-f00d-[phone-A]"),
        ("x 729e9f94-099b-4703-8ca7-ab03001234 567", None, "x 729e9f94-099b-4703-8ca7-ab[phone-A]"),  # 10, no UUID
        # Upper case is a UUID too.
        (f"Order {UUID.upper()}-20261223-174135 is ready.", None, f"Order {UUID.upper()}-20261223-174135 is ready."),
    ],
)
def test_only_a_uuid_and_a_call_ids_date_after_it_are_given_back(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


@pytest.mark.parametrize(
    "call_id", [f"call-{UUID}-11-2345-6786", f"call-{UUID}/4155550132", f"call_{UUID}_(11)_2345-6786"]
)
def test_a_call_id_with_a_number_after_its_uuid_is_warned_about(call_id):
    # The second review: masking the UUID hid the digits a match starts from.
    assert has_phone(call_id)


@pytest.mark.parametrize(
    "call_id",
    [f"call-{UUID}-0300-1234567", f"call_{UUID}-11-2345-6786-20261223-174135"],
)
def test_a_call_id_with_a_number_joined_to_its_uuid_is_warned_about(call_id):
    # The third review: 0.2.0's pattern does not start a number right after "7-", so only what follows the UUID, read
    # on its own, shows it.
    assert has_phone(call_id, "PK")


def test_a_date_after_a_uuid_is_given_back_only_as_a_call_ids_date_and_time(call_data):
    # The third review: "(20120512" after a UUID is a Danish number; only "-yyyymmdd-hhmmss" is a call id's stamp.
    text = f"{UUID.upper()}(20120512"
    assert text_after(call_data, text, region="AU") == f"{UUID.upper()}[phone-A]"  # the bracket in the label


def test_a_number_after_a_uuid_not_ending_in_0_is_warned_about_without_a_country():
    # Only the call id read without its UUID shows "0300-1234567": no match starts inside "...b0c3".
    assert has_phone("call-729e9f94-099b-4703-8ca7-7bc37f49b0c3-0300-1234567")


def test_a_date_after_a_uuid_with_no_time_after_it_stays_replaced(call_data):
    assert text_after(call_data, f"x {UUID}-20120512 ok") == f"x {UUID}-[phone-A] ok"
