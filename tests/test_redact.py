import json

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
    ("0300 0000001 150 rupees", "PK", "[phone-A] 150 rupees"),
    ("0300 0000001 22:00", "PK", "[phone-A] 22:00"),
    ("0300-0000001. 2026-12-18", "PK", "[phone-A]. 2026-12-18"),
    ("Call 415 555 0132.", "US", "Call [phone-A]."),
    ("Call 138 0000 0000.", "CN", "Call [phone-A]."),
]


@pytest.mark.parametrize(("text", "region", "after"), CLOSED_HOLES)
def test_a_hole_of_0_2_0_is_closed_by_the_projects_country(call_data, text, region, after):
    assert text_after(call_data, text, region=region) == after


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


def test_a_number_written_like_an_amount_is_seen_with_a_country(call_data):
    """'3,000,000,000': a recogniser's way of writing 300 0000000; 0.2.0 left it in the text."""
    assert (
        text_after(call_data, "My callback number is 3,000,000,000.", region="PK") == "My callback number is [phone-A]."
    )
