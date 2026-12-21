"""The rules about order, phrases and repeated questions, and the check that comes with them."""

import pytest

from voiceregress.evaluation.checks import judge
from voiceregress.evaluation.phrases import says
from voiceregress.evaluation.rules import build_rule
from voiceregress.regression.approval import verify
from voiceregress.regression.draft import draft
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation


def a_call(*steps):
    """("agent" | "caller", text), (tool name, arguments) or (tool name, arguments, ok), in order."""
    events = []

    def add(**event):
        events.append({"seq": len(events) + 1, "offset_ms": len(events) * 100, **event})

    for name, what, *ok in steps:
        if name in ("agent", "caller"):
            add(type="turn", speaker=name, text=what)
            continue
        add(type="tool_call", id=f"t{len(events) + 1}", name=name, arguments=what)
        if ok:
            add(type="tool_result", call_id=events[-1]["id"], ok=ok[0], content="x")
    return parse(
        CallRecord,
        {
            "schema_version": 1,
            "call_id": "c",
            "source": {"framework": "x", "agent_name": "x", "importer": "x"},
            "started_at": "2026-12-18T10:00:00Z",
            "ended_at": "2026-12-18T10:10:00Z",
            "events": events,
        },
    )


def found(rule, *steps):
    return [f.event_seq for f in build_rule(rule).check(a_call(*steps))]


SAID = {"rule": "required_first", "tool": "book", "said": ["my address", "my number"]}
AFTER = {"rule": "required_first", "tool": "book", "tools": ["look_up"]}


def test_a_tool_called_before_the_agent_said_what_it_must():
    steps = [
        ("caller", "What is my address? I have my number."),  # the caller's words do not count
        ("book", {}, False),
        ("agent", "My address is 1 Road."),
        ("book", {}, False),
        ("agent", "My  Number is 5."),
        ("book", {}, True),
    ]
    assert found(SAID, *steps) == [2, 5]
    findings = build_rule(SAID).check(a_call(*steps))
    assert "'my address'" in findings[0].message
    assert "'my number'" in findings[0].message
    assert "'my address'" not in findings[1].message
    assert findings[0].evidence == (1,)


def test_a_tool_called_before_another_has_succeeded():
    assert found(AFTER, ("caller", "Hi"), ("book", {})) == [2]
    assert found(AFTER, ("caller", "Hi"), ("look_up", {}, False), ("book", {})) == [4]
    assert found(AFTER, ("caller", "Hi"), ("look_up", {}, True), ("book", {})) == []
    assert found(AFTER, ("caller", "Hi"), ("look_up", {}), ("book", {})) == []  # its result was not recorded


def test_a_tool_must_not_be_asked_for_together_with_the_one_it_needs():
    call = a_call(("caller", "Hi"), ("look_up", {}), ("book", {}))
    data = call.model_dump()
    data["events"].append(
        {"type": "tool_result", "seq": 9, "offset_ms": 900, "call_id": "t2", "ok": True, "content": "x"}
    )
    assert [f.event_seq for f in build_rule(AFTER).check(parse(CallRecord, data))] == [3]


def test_a_record_without_the_agents_lines_accuses_nobody():
    assert found(SAID, ("caller", "Hi"), ("book", {})) == []


def test_required_first_becomes_a_test_that_fails_on_the_call():
    call = a_call(("agent", "Hello"), ("caller", "Total 5."), ("book", {}, False))
    case = draft(call, build_rule(SAID | {"name": "address-first"}).check(call)[0])
    assert case.test_id == "c-3-address-first"
    assert verify(call, case)
    assert judge(case, Observation(said="My address is 1 Road and my number is 5.")) == []


NEVER = {"rule": "never_say", "pattern": r"as an ai|don't know"}


def test_a_phrase_the_agent_must_never_say():
    steps = [("caller", "Are you a bot? As an AI?"), ("agent", "Yes,\nas  an AI I am."), ("agent", "I don’t know.")]
    assert found(NEVER, *steps) == [2, 3]
    call = a_call(*steps)
    case = draft(call, build_rule(NEVER).check(call)[0])
    assert verify(call, case)
    assert judge(case, Observation(said="I would like to order.")) == []
    assert judge(case, Observation(said="AS AN AI, no.")) != []


ASKED = {"rule": "asked_again", "question": r"delivery fee[^.?!]*\?", "answer": r"delivery fee[^.?!]*\d"}


def test_a_question_asked_again_after_its_answer():
    ask, answer = ("agent", "What is the delivery fee?"), ("caller", "The delivery fee is 150.")
    assert found(ASKED, ask, answer, ("agent", "So the delivery fee is 150."), ask) == [4]
    assert found(ASKED, ask, ("caller", "Hold on."), ask, answer) == []
    assert found(ASKED, answer, ask) == [2]  # the caller had said it before it was ever asked
    call = a_call(ask, answer, ask)
    [finding] = build_rule(ASKED).check(call)
    assert finding.evidence == (2,)
    assert verify(call, draft(call, finding))


def test_a_tool_that_recorded_the_answer_answers_the_question():
    rule = {"rule": "asked_again", "question": r"fee.*\?", "answered_by": "set_fee"}
    ask = ("agent", "What is the fee?")
    assert found(rule, ask, ("caller", "150"), ("set_fee", {}, False), ask) == []
    assert found(rule, ask, ("caller", "150"), ("set_fee", {}, True), ask) == [5]


@pytest.mark.parametrize(
    ("config", "words"),
    [
        ({"rule": "never_say", "pattern": "("}, "pattern"),
        ({"rule": "never_say", "pattern": "a*"}, "every"),
        ({"rule": "never_say", "pattern": "a", "tool": "x"}, "tool"),
        ({"rule": "never_say", "pattern": "a", "name": "../x"}, "name"),
        ({"rule": "required_first", "tool": "book"}, "said"),
        ({"rule": "required_first", "tool": "book", "said": ["("]}, "said"),
        ({"rule": "asked_again", "question": "a"}, "answer"),
        ({"rule": "nope"}, "required_first"),
    ],
)
def test_a_rule_that_cannot_work_is_refused(config, words):
    with pytest.raises(SchemaError, match=words):
        build_rule(config)


def test_a_name_tells_two_rules_of_one_kind_apart():
    rule = build_rule({"rule": "argument_said", "tool": "a", "argument": "b", "name": "minutes"})
    assert rule.id == "minutes"
    assert build_rule(NEVER).id == "never_say"


def test_a_pattern_in_a_test_file_is_checked_too(call_data):
    data = {
        "schema_version": 1,
        "test_id": "t",
        "mode": "transcript",
        "origin": {"call_id": "c", "rule": "r", "event_seq": 1},
        "started_at": "2026-12-18T10:00:00Z",
        "caller_lines": ["x"],
        "expect": [{"check": "not_said", "pattern": "("}],
    }
    with pytest.raises(SchemaError, match="pattern"):
        parse(TestCase, data)
    data["expect"][0] = {"check": "from_the_future"}
    with pytest.raises(SchemaError, match="from_the_future"):
        parse(TestCase, data)


def test_says_ignores_capitals_spacing_and_curly_quotes():
    assert says("i'd like", "Well, I’d\n  LIKE one.")
    assert not says("i'd like", "I want one.")
