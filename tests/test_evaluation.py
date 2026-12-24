from decimal import Decimal

import pytest

from voiceregress.evaluation.checks import judge
from voiceregress.evaluation.numbers import said_numbers
from voiceregress.evaluation.rules import ArgumentSaid, build_rule
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase, ToolCall
from voiceregress.schema.contracts import Observation


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("The total is 1,750 rupees.", 1750),
        ("about 40-40 minutes", 40),
        ("Rs.300 only", 300),
        ("forty minutes", 40),
        ("forty-five minutes", 45),
        ("one thousand seven hundred and fifty", 1750),
        ("fourteen fifty", 1450),
        ("two hundred", 200),
        ("1.5 litres", "1.5"),
        ("seven fifty", 750),
        ("1 thousand 5 hundred", 1500),
        ("one thousand, seven hundred", 1700),
        ("1,50,000", 150000),
        ("1.5 lakh", 150000),
        ("one lakh fifty thousand", 150000),
        ("about 2k", 2000),
    ],
)
def test_numbers_are_read_from_speech(text, number):
    assert Decimal(number) in said_numbers(text)


def test_a_list_of_numbers_is_not_one_number():
    assert said_numbers("14, 15?") == {Decimal(14), Decimal(15)}
    assert said_numbers("It is ready.") == set()


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("half an hour", 30),
        ("about an hour", 60),
        ("one and a half hours", 90),
        ("an hour and a half", 90),
        ("2 hours", 120),
        ("forty minutes", 40),
        ("1 hour 15 minutes", 75),
        ("one hour forty five", 105),
        ("2 hrs", 120),
        ("a quarter of an hour", 15),
        ("three quarters of an hour", 45),
        ("an hour and a quarter", 75),
    ],
)
def test_times_are_read_as_minutes_only_when_asked(text, minutes):
    assert Decimal(minutes) in said_numbers(text, "minutes")
    if "minutes" not in text:
        assert Decimal(minutes) not in said_numbers(text)


def test_an_invented_number_is_found_once_where_it_happened(call_data):
    findings = ArgumentSaid("confirm", "minutes", "minutes").check(parse(CallRecord, call_data))
    assert [f.event_seq for f in findings] == [6]
    assert findings[0].evidence == (4, 5)
    assert "45" in findings[0].message
    assert ArgumentSaid("confirm", "total").check(parse(CallRecord, call_data)) == []


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("Total is 1700. Forty minutes.", {1700, 40}),
        ("The total is one thousand. Forty minutes.", {1000, 40}),
        ("Not twenty. Five.", {20, 5}),
        ("1700 forty minutes", {1700, 40}),
    ],
)
def test_numbers_are_not_joined_across_sentences(text, numbers):
    assert said_numbers(text) == {Decimal(n) for n in numbers}


def test_part_of_an_hour_is_not_an_hour():
    for text in ("half an hour", "a quarter of an hour", "three quarters of an hour"):
        assert Decimal(60) not in said_numbers(text, "minutes")
    assert Decimal(30) not in said_numbers("one and a half hours", "minutes")


@pytest.mark.parametrize("value", [None, "soon", True, [45], {}])
def test_a_value_that_is_not_a_number_is_no_finding(call_data, value):
    call_data["events"][5]["arguments"]["minutes"] = value
    assert ArgumentSaid("confirm", "minutes").check(parse(CallRecord, call_data)) == []
    del call_data["events"][5]["arguments"]["minutes"]
    assert ArgumentSaid("confirm", "minutes").check(parse(CallRecord, call_data)) == []


def test_a_rule_is_built_from_the_project_configuration():
    rule = build_rule({"rule": "argument_said", "tool": "confirm", "argument": "minutes", "unit": "minutes"})
    assert rule == ArgumentSaid("confirm", "minutes", "minutes")
    for bad in ({"rule": "nope"}, {"rule": "argument_said", "tool": "x"}, {"tool": "x"}, "x"):
        with pytest.raises(SchemaError):
            build_rule(bad)


def case(*expect):
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "t",
            "mode": "transcript",
            "origin": {"call_id": "c", "rule": "r", "event_seq": 1},
            "started_at": "2026-12-18T10:00:00Z",
            "history": [
                {"type": "turn", "speaker": "caller", "text": "It takes 40 minutes."},
                {"type": "turn", "speaker": "agent", "text": "So 45?"},
            ],
            "caller_lines": ["The total is 1,750."],
            "expect": list(expect),
        },
    )


def called(name, **arguments):
    return Observation(tool_calls=(ToolCall(id="1", name=name, arguments=arguments),))


def test_argument_said_is_judged_on_what_the_caller_said():
    c = case({"check": "argument_said", "tool": "confirm", "argument": "minutes"})
    assert judge(c, called("confirm", minutes=40)) == []
    assert judge(c, called("confirm", minutes=45)) != []  # only the agent said 45
    assert judge(c, Observation(said="How long will it take?")) == []


def test_an_agent_that_does_nothing_fails():
    c = case({"check": "argument_said", "tool": "confirm", "argument": "minutes"})
    assert judge(c, Observation(said="  ")) != []


def test_tool_checks():
    must = case({"check": "tool_called", "tool": "confirm", "arguments": {"total": 1750}})
    assert judge(must, called("confirm", total=1750.0, minutes=40)) == []
    assert judge(must, called("confirm", total=1700)) != []
    assert judge(must, called("other")) != []
    never = case({"check": "tool_not_called", "tool": "confirm"})
    assert judge(never, called("other")) == []
    assert judge(never, called("confirm")) != []


def test_a_record_without_the_callers_lines_accuses_nobody(call_data):
    call_data["events"] = [e for e in call_data["events"] if e.get("speaker") != "caller"]
    assert ArgumentSaid("confirm", "minutes").check(parse(CallRecord, call_data)) == []


@pytest.mark.parametrize("value", ["45 minutes", "45 min", "forty-five", [45], "soon", True])
def test_a_repeated_mistake_fails_however_the_value_is_written(value):
    c = case({"check": "argument_said", "tool": "confirm", "argument": "minutes", "unit": "minutes"})
    assert judge(c, called("confirm", minutes=value)) != []


def test_a_said_value_passes_however_it_is_written():
    c = case({"check": "argument_said", "tool": "confirm", "argument": "minutes", "unit": "minutes"})
    for value in (40, 40.0, "40", "40 minutes", "forty minutes"):
        assert judge(c, called("confirm", minutes=value)) == []
    assert judge(c, called("confirm", minutes=None)) == []
    assert judge(c, called("confirm")) == []


def test_arguments_that_could_not_be_read_fail():
    c = case({"check": "argument_said", "tool": "confirm", "argument": "minutes"})
    assert judge(c, called("confirm", invalid_json='{"minutes": 45')) != []


def test_a_value_written_as_text_is_found_in_a_call(call_data):
    call_data["events"][5]["arguments"]["minutes"] = "45 minutes"
    assert len(ArgumentSaid("confirm", "minutes").check(parse(CallRecord, call_data))) == 1


def heard_case(*checks):
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "a",
            "mode": "audio",
            "origin": {"call_id": "call-1", "rule": "heard", "event_seq": 5},
            "started_at": "2026-12-18T15:44:24+05:00",
            "clip": {"file": "clips/a.wav", "sha256": "ab" * 32, "sample_rate": 16000, "from_ms": 20, "to_ms": 990},
            "caller_lines": ["We have chicken karahi for 1450."],
            "expect": list(checks),
        },
    )


@pytest.mark.parametrize(
    ("heard", "reasons"),
    [
        ("We have chicken karahi for 1,450.", 0),
        ("We have chicken Karahi for fourteen fifty.", 0),
        ("Could I For 14, 15?", 2),
        ("chicken karahi for 14 and 15", 1),
    ],
)
def test_what_was_heard_is_judged(heard, reasons):
    case = heard_case({"check": "heard", "pattern": "karahi"}, {"check": "heard_number", "number": 1450})
    assert len(judge(case, Observation(heard=heard))) == reasons


def test_a_mishearing_is_reported_with_what_was_heard():
    case = heard_case({"check": "heard", "pattern": "karahi"}, {"check": "heard_number", "number": 1450})
    assert judge(case, Observation(heard="Could I For 14, 15?")) == [
        "heard 'Could I For 14, 15?', which does not match 'karahi'",
        "heard 'Could I For 14, 15?', which does not hold the number 1450",
    ]


def test_hearing_nothing_fails():
    case = heard_case({"check": "heard", "pattern": "karahi"})
    assert judge(case, Observation(heard="  ")) == ["the recogniser heard nothing"]


def test_two_numbers_said_apart_are_not_heard_as_one():
    case = heard_case({"check": "heard_number", "number": 1450})
    assert judge(case, Observation(heard="fourteen, fifty"))
    assert not judge(case, Observation(heard="karahi for 1,450"))


def test_a_number_from_a_tools_result_counts_as_given():
    from voiceregress.evaluation.checks import judge
    from voiceregress.schema.cases import TestCase
    from voiceregress.schema.cases import ToolCall as Call
    from voiceregress.schema.contracts import Observation

    case = parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "t",
            "mode": "transcript",
            "origin": {"call_id": "c", "rule": "argument_said", "event_seq": 9},
            "started_at": "2026-12-18T15:44:24+05:00",
            "caller_lines": ["When will it come?"],
            "already_done": [
                {"type": "tool_call", "id": "e", "name": "eta", "arguments": {}},
                {"type": "tool_result", "call_id": "e", "ok": True, "content": "Delivery takes 45 minutes."},
            ],
            "expect": [{"check": "argument_said", "tool": "confirm", "argument": "minutes", "unit": "minutes"}],
        },
    )
    seen = Observation(tool_calls=(Call(id="c", name="confirm", arguments={"minutes": 45}),))
    assert judge(case, seen) != []  # by default only the caller gives the number
    counted = case.model_copy(update={"expect": [case.expect[0].model_copy(update={"from_tools": True})]})
    assert judge(counted, seen) == []
    assert judge(counted, Observation(tool_calls=(Call(id="c", name="confirm", arguments={"minutes": 50}),))) != []


@pytest.mark.parametrize(("said", "minutes"), [("ready in half an hour", 30), ("about 2 hours", 120)])
def test_a_time_said_in_words_is_no_finding_when_the_tool_gets_it_in_minutes(call_data, said, minutes):
    call_data["events"][4]["text"] = f"It’s 1,750 rupees, {said}."
    call_data["events"][5]["arguments"]["minutes"] = minutes
    assert ArgumentSaid("confirm", "minutes", "minutes").check(parse(CallRecord, call_data)) == []
