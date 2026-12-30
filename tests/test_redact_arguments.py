"""Milestone 30: the names, addresses and emails the agent passed to its tools are replaced wherever they are."""

import json
import re
from copy import deepcopy

import pytest

from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
from voiceregress.store.redact import Redaction, redact

BOOKING = {
    "schema_version": 1,
    "call_id": "call-2",
    "source": {"framework": "livekit", "agent_name": "clinic", "importer": "test"},
    "started_at": "2026-12-31T10:00:00+05:00",
    "ended_at": "2026-12-31T05:01:00Z",
    "events": [
        {"type": "turn", "seq": 1, "offset_ms": 0, "speaker": "agent", "text": "May I have your name and address?"},
        {
            "type": "turn",
            "seq": 2,
            "offset_ms": 900,
            "speaker": "caller",
            "text": "It's sara   malik, House 12, Street 5, Islamabad. Email sara@example.com.",
        },
        {
            "type": "tool_call",
            "seq": 3,
            "offset_ms": 1200,
            "id": "t1",
            "name": "book",
            "arguments": {
                "customer_name": "Sara Malik",
                "address": "House 12, Street 5, Islamabad",
                "minutes": 45,
                "contact": {"email": "sara@example.com"},
            },
        },
        {
            "type": "tool_result",
            "seq": 4,
            "offset_ms": 1300,
            "call_id": "t1",
            "ok": True,
            "content": "Booked: Sara Malik",
        },
        {
            "type": "turn",
            "seq": 5,
            "offset_ms": 2000,
            "speaker": "agent",
            "text": "Thanks, Sara. Mr Malik's cake is a Saralee.",
        },
    ],
}


def imported(changes=None, **options):
    data = deepcopy(BOOKING)
    for seq, fields in (changes or {}).items():
        data["events"][seq - 1].update(fields)
    call, counts = redact(parse(CallRecord, data), parse(Redaction, options))
    return call, counts, json.dumps(call.model_dump(mode="json"))


def test_what_the_tool_was_given_is_gone_from_every_text_of_the_call():
    call, counts, text = imported()
    for personal in ("Sara Malik", "sara", "Malik", "House 12", "Islamabad", "sara@example.com"):
        assert personal.lower() not in text.lower().replace("saralee", ""), personal
    booked = call.events[2].arguments
    assert booked["customer_name"] == "[name-A]" and booked["address"] == "[address-A]"
    assert booked["contact"] == {"email": "[email-A]"}
    assert call.events[1].text == "It's [name-A], [address-A]. Email [email-A]."
    assert call.events[3].content == "Booked: [name-A]"
    assert counts["name"] >= 4 and counts["address"] == 2 and counts["email"] == 2


def test_a_word_of_a_name_alone_takes_the_names_label_but_not_inside_a_longer_word():
    call, _, _ = imported()
    assert call.events[4].text == "Thanks, [name-A]. Mr [name-A]'s cake is a Saralee."


def test_numbers_and_the_calls_structure_stay():
    call, _, _ = imported({3: {"name": "sara"}})
    assert call.events[2].name == "sara" and call.events[2].arguments["minutes"] == 45


def test_it_can_be_turned_off():
    call, counts, _ = imported(arguments={})
    assert call.events[2].arguments["customer_name"] == "Sara Malik" and "name" not in counts


def test_a_project_names_its_own_arguments_and_kinds():
    call, _, text = imported(
        {3: {"arguments": {"patient_full_name": "Ayesha Khan"}}, 2: {"text": "Ayesha Khan here."}},
        arguments={"patient": ["patient_full_name"]},
    )
    assert call.events[1].text == "[patient-A] here." and "Ayesha" not in text
    assert "[patient-A]" in text and call.events[0].text == "May I have your name and address?"


def test_two_people_keep_two_labels_and_a_shared_first_name_takes_one_of_them():
    call, _, text = imported(
        {
            3: {"arguments": {"customer_name": "Sara Malik", "contact_name": "Sara Khan"}},
            5: {"text": "Sara Malik, Sara Khan and Sara."},
        }
    )
    assert "Sara" not in text
    assert call.events[4].text in ("[name-A], [name-B] and [name-A].", "[name-A], [name-B] and [name-B].")


def test_a_value_with_regex_characters_is_taken_as_written():
    call, _, _ = imported(
        {3: {"arguments": {"customer_name": "J. (Jo) Smith?"}}, 2: {"text": "J. (Jo) Smith? Yes. Jo"}}
    )
    assert call.events[1].text == "[name-A] Yes. [name-A]"


@pytest.mark.parametrize("value", ["", " ", "J", "[name-A]"])
def test_a_value_too_short_or_already_a_label_is_left(value):
    call, counts, _ = imported({3: {"arguments": {"customer_name": value}}, 2: {"text": "J and [name-A] and Sara."}})
    assert call.events[1].text == "J and [name-A] and Sara." and "name" not in counts


def test_redacting_twice_changes_nothing_more():
    once, _, _ = imported()
    again, counts = redact(once, Redaction())
    assert again == once and not counts


def test_an_arguments_own_name_is_the_tools_and_stays():
    call, _, _ = imported({3: {"arguments": {"customer_name": "Sara Malik", "extra": {"sara": 1}}}})
    assert call.events[2].arguments["extra"] == {"sara": 1}


def test_a_value_inside_a_longer_one_does_not_split_it():
    call, _, _ = imported(
        {3: {"arguments": {"last_name": "Malik", "contact_name": "Sara Malik"}}, 2: {"text": "Sara Malik. Malik."}}
    )
    first, second = call.events[1].text.rstrip(".").split(". ")
    assert re.fullmatch(r"\[name-[A-Z]\]", first) and re.fullmatch(r"\[name-[A-Z]\]", second) and first != second


def test_an_address_is_replaced_whole_and_its_words_alone_stay():
    call, _, _ = imported({5: {"text": "Which street, and which house?"}})
    assert call.events[4].text == "Which street, and which house?"


def test_argument_names_are_matched_in_any_case():
    call, _, _ = imported({3: {"arguments": {"Customer_Name": "Sara Malik"}}})
    assert call.events[2].arguments["Customer_Name"] == "[name-A]"


def test_a_test_drafted_from_the_call_shows_the_model_the_label_it_must_pass_on():
    from voiceregress.regression.approval import verify
    from voiceregress.regression.draft import draft
    from voiceregress.schema.cases import ToolCalledCheck
    from voiceregress.schema.contracts import Finding

    call, _, _ = imported()
    wanted = ToolCalledCheck(tool="book", arguments={"customer_name": "[name-B]"})  # the call booked [name-A]
    case = draft(call, Finding(rule="x", event_seq=3, message="m", evidence=(), expectation=wanted))
    assert case.caller_lines == ["It's [name-A], [address-A]. Email [email-A]."]
    assert verify(call, case)  # the call fails it: it booked [name-A]
