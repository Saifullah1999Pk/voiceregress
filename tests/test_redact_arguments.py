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


def test_naming_no_arguments_of_ones_own_keeps_the_usual_ones():
    call, counts, _ = imported(arguments={})
    assert call.events[2].arguments["customer_name"] == "[name-A]" and counts["name"]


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
    assert call.events[1].text == "[name-A]? Yes. [name-A]"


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


# Review of Milestone 30.
def test_a_name_never_takes_part_of_a_phone_number():
    """'Oh' is a spoken 0: the phone number goes whole first, then the name."""
    call, counts, text = imported(
        {
            3: {"arguments": {"customer_name": "Sandra Oh"}},
            2: {"text": "Sandra Oh, four one five, five five five, oh one three two."},
        },
        region="US",
    )
    assert "one three two" not in text and counts["phone"] >= 1
    assert call.events[1].text.startswith("[name-A]")


def test_a_pattern_of_the_project_sees_the_text_as_said():
    call, _, _ = imported(
        {3: {"arguments": {"customer_name": "Sara Malik"}}, 2: {"text": "my name is Sara Malick"}},
        patterns={"person": ["(?<=my name is )[a-z]+ [a-z]+"]},
    )
    assert call.events[1].text == "my name is [person-A]"


@pytest.mark.parametrize("value", ["Customer Name", "Name", "phone"])
def test_nothing_is_replaced_inside_a_label_and_twice_changes_nothing(value):
    once, _, text = imported(
        {3: {"arguments": {"customer_name": value, "first_name": "Sara"}}, 2: {"text": "I am Sara, 0300 1234567."}}
    )
    assert "[[" not in text and "-A]-" not in text
    again, counts = redact(once, Redaction())
    assert again == once and not counts


@pytest.mark.parametrize("placeholder", ["not given", "Unknown", "N/A", "guest", "Customer"])
def test_a_placeholder_value_is_no_name(placeholder):
    call, counts, _ = imported(
        {
            3: {"arguments": {"customer_name": placeholder}},
            2: {"text": "No, not given, unknown, n/a: a guest customer."},
        }
    )
    assert call.events[1].text == "No, not given, unknown, n/a: a guest customer." and "name" not in counts


def test_titles_and_particles_of_a_name_are_not_replaced_alone():
    call, _, _ = imported(
        {
            3: {"arguments": {"full_name": "Dr Maria de la Cruz"}},
            2: {"text": "Dr Maria de la Cruz. Cruz. Ask the dr de la casa."},
        }
    )
    assert call.events[1].text == "[name-A]. [name-A]. Ask the dr de la casa."


def test_punctuation_between_a_values_words_may_differ():
    call, _, _ = imported(
        {
            3: {"arguments": {"address": "12 Baker Street, London", "email": "sara@example.com"}},
            2: {"text": "12 Baker Street London; email sara at example.com? Sara@Example.com."},
        }
    )
    assert call.events[1].text == "[address-A]; email sara at example.com? [email-A]."


def test_a_projects_own_argument_names_add_to_the_usual_ones():
    args = {"guest": "Sara Malik", "customer_name": "Ali Khan", "email": "sara@example.com"}
    call, _, _ = imported(
        {3: {"arguments": args}, 2: {"text": "Sara, Ali, sara@example.com"}}, arguments={"name": ["guest"]}
    )
    assert call.events[1].text == "[name-A], [name-B], [email-A]"


def test_the_usual_names_can_be_turned_off():
    call, counts, _ = imported(default_arguments=False)
    assert call.events[2].arguments["customer_name"] == "Sara Malik" and "name" not in counts


@pytest.mark.parametrize(
    ("arguments", "message"),
    [({"phone": ["mobile"]}, "phone"), ({"name": ["guest"], "account": ["guest"]}, "guest")],
)
def test_a_kind_that_cannot_work_is_refused(arguments, message):
    from voiceregress.schema.base import SchemaError

    with pytest.raises(SchemaError, match=message):
        parse(Redaction, {"arguments": arguments})


# Second review of Milestone 30.
@pytest.mark.parametrize(
    ("arguments", "said", "options", "gone"),
    [
        (
            {"address": "House 12, Street 5, Islamabad, 0300 1234567"},
            "House 12, Street 5, Islamabad, 0300 1234567.",
            {"region": "PK"},
            "Islamabad",
        ),
        ({"email": "sara03001234567@gmail.com"}, "It's sara03001234567@gmail.com.", {"region": "PK"}, "gmail"),
        (
            {"address": "House 12, Street 5, Islamabad"},
            "House 12, Street 5, Islamabad.",
            {"patterns": {"address": [r"house \d+"]}},
            "Islamabad",
        ),
    ],
)
def test_a_value_a_phone_or_a_pattern_took_part_of_is_still_replaced_whole(arguments, said, options, gone):
    call, _, text = imported({3: {"arguments": arguments}, 2: {"text": said}}, **options)
    assert gone not in text, text
    kind = next(iter(arguments))
    label = call.events[2].arguments[kind]
    assert re.fullmatch(rf"\[{kind}-[A-Z]\]", label) and label in call.events[1].text, call.events[1].text
    assert call.events[1].text.count("[") == 1, call.events[1].text


def test_a_name_a_pattern_took_part_of_leaves_no_trace():
    """A pattern that looks at the words around (here "my name is") cannot be run on the value alone: the person can
    get two labels, but none of the name stays."""
    call, _, _ = imported(
        {3: {"arguments": {"customer_name": "Sara Malik"}}, 2: {"text": "my name is Sara Malik"}},
        patterns={"name": ["(?<=my name is )sara"]},
    )
    assert re.fullmatch(r"my name is \[name-[A-Z]\]( \[name-[A-Z]\])?", call.events[1].text), call.events[1].text


@pytest.mark.parametrize("value", ["Unknown Caller", "not specified", "N.A.", "Anonymous caller"])
def test_a_near_placeholder_replaces_no_ordinary_word(value):
    call, _, _ = imported(
        {3: {"arguments": {"customer_name": value}}, 2: {"text": "The caller is unknown; I have not specified."}}
    )
    assert call.events[1].text == "The caller is unknown; I have not specified."


@pytest.mark.parametrize("value", ["12 5", "Dr", "Mr Dr"])
def test_a_value_with_no_name_in_it_is_left(value):
    call, _, _ = imported(
        {3: {"arguments": {"customer_name": value}}, 2: {"text": "Table 12, 5 people, al fresco, dr."}}
    )
    assert call.events[1].text == "Table 12, 5 people, al fresco, dr."


def test_a_name_with_vowel_signs_is_one_word():
    call, _, _ = imported({3: {"arguments": {"customer_name": "राहुल शर्मा"}}, 2: {"text": "मैं राहुल हूँ, रोहिल नहीं। शर्त"}})
    assert call.events[1].text == "मैं [name-A] हूँ, रोहिल नहीं। शर्त"


def test_a_project_kind_cannot_take_a_usual_argument_silently():
    from voiceregress.schema.base import SchemaError

    with pytest.raises(SchemaError, match="customer_name"):
        parse(Redaction, {"arguments": {"account": ["customer_name"]}})
    parse(Redaction, {"arguments": {"account": ["customer_name"]}, "default_arguments": False})


def test_checking_the_values_counts_nothing():
    _, counts, _ = imported(
        {
            3: {"arguments": {"address": "House 12, Islamabad, 0300 1234567"}},
            2: {"text": "House 12, Islamabad, 0300 1234567."},
        },
        region="PK",
    )
    assert counts == {"phone": 2, "address": 2}


def test_a_value_of_placeholder_words_of_any_kind_is_left():
    call, _, _ = imported({3: {"arguments": {"address": "unknown caller"}}, 2: {"text": "An unknown caller."}})
    assert call.events[1].text == "An unknown caller."


def test_a_names_placeholder_word_is_not_replaced_alone():
    call, _, _ = imported({3: {"arguments": {"customer_name": "Sara Guest"}}, 2: {"text": "Sara Guest. A guest."}})
    assert call.events[1].text == "[name-A]. A guest."


def test_a_word_is_not_matched_before_the_mark_that_completes_its_last_letter():
    call, _, _ = imported({3: {"arguments": {"customer_name": "राह शर्मा"}}, 2: {"text": "राहुल"}})
    assert call.events[1].text == "राहुल"


# Third check of Milestone 30.
@pytest.mark.parametrize("value", ["Le", "Na", "Van", "Al", "Du"])
def test_a_one_word_surname_that_is_also_a_particle_is_replaced(value):
    call, _, _ = imported({3: {"arguments": {"last_name": value}}, 2: {"text": f"I am {value}."}})
    assert call.events[1].text == "I am [name-A]." and call.events[2].arguments["last_name"] == "[name-A]"


@pytest.mark.parametrize(
    ("said", "options"),
    [
        ("House 12, Street 5, Islamabad 0300 1234567 2 pizzas", {"region": "PK"}),
        ("Flat 3, Gulberg, 0300 1234567 0301 7654321", {}),
    ],
)
def test_a_phone_the_call_labels_otherwise_than_the_value_still_takes_the_value(said, options):
    value = said.rsplit(" 2 pizzas", 1)[0] if "pizzas" in said else "Flat 3, Gulberg, 0300 1234567"
    call, _, text = imported({3: {"arguments": {"address": value}}, 2: {"text": said}}, **options)
    assert "Islamabad" not in text and "Gulberg" not in text, call.events[1].text
    assert call.events[1].text.startswith("[address-A]"), call.events[1].text


def test_a_value_a_pattern_took_whole_keeps_the_patterns_label():
    call, _, _ = imported(
        {3: {"arguments": {"address": "Gulberg"}}, 2: {"text": "Gulberg and Model Town."}},
        patterns={"location": ["gulberg|model town"]},
    )
    assert call.events[1].text == "[location-A] and [location-B]."


def test_an_accent_written_as_its_own_mark_still_matches():
    import unicodedata

    call, _, _ = imported(
        {3: {"arguments": {"customer_name": "José"}}, 2: {"text": unicodedata.normalize("NFD", "José here")}}
    )
    assert call.events[1].text == "[name-A] here"


# Fourth check of Milestone 30.
def test_a_value_of_one_word_and_a_number_does_not_take_another_number():
    call, _, _ = imported(
        {
            3: {"arguments": {"address": "Tel 0300 1234567"}},
            2: {"text": "Tel 0300 1234567. My friend: tel 0301 7654321"},
        },
        region="PK",
    )
    first, second = call.events[1].text.split(". My friend: ")
    assert first == "[address-A]" and re.fullmatch(r"tel \[phone-[A-Z]\]", second), call.events[1].text


@pytest.mark.parametrize("value", ["the caller", "The Customer", "my name"])
def test_a_value_of_filler_and_placeholder_words_is_left(value):
    call, _, _ = imported(
        {3: {"arguments": {"contact_name": value}}, 2: {"text": "Is the caller there? The customer, my name."}}
    )
    assert call.events[1].text == "Is the caller there? The customer, my name."


def test_a_particle_of_a_name_after_a_title_is_replaced():
    call, _, _ = imported(
        {3: {"arguments": {"customer_name": "Thi Le"}}, 2: {"text": "Ms Le here, Mr. Le too; le monde."}}
    )
    assert call.events[1].text == "[name-A] here, [name-A] too; le monde."


@pytest.mark.parametrize("value", ["An", "Mr An", "My"])
def test_a_name_that_is_also_a_filler_word_is_replaced(value):
    call, _, _ = imported({3: {"arguments": {"first_name": value}}, 2: {"text": f"This is {value}."}})
    assert call.events[1].text == "This is [name-A].", call.events[1].text


# Fifth check of Milestone 30.
def test_a_given_name_that_is_also_a_filler_word_is_replaced_alone():
    call, _, _ = imported({3: {"arguments": {"customer_name": "An Nguyen"}}, 2: {"text": "Thanks, An. Ms An."}})
    assert call.events[1].text == "Thanks, [name-A]. Ms [name-A]."


@pytest.mark.parametrize("value", ["Le Thi Hoa", "Mr Le"])
def test_a_particle_surname_first_or_after_a_title_is_replaced_after_a_title(value):
    call, _, _ = imported({3: {"arguments": {"customer_name": value}}, 2: {"text": "Ms Le here; le monde."}})
    assert call.events[1].text == "[name-A] here; le monde."
