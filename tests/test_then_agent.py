"""Milestone 24: an audio_then_agent test plays the clip into the recogniser, gives what it heard to the agent as the
caller's line, and judges the agent's step against what the caller really said (ADR-11)."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from voiceregress.evaluation.checks import judge
from voiceregress.evaluation.rules import ArgumentSaid
from voiceregress.regression.approval import ApprovalError, approve, is_approved, verify
from voiceregress.regression.chain import ThenAgentDriver
from voiceregress.regression.run import run_case
from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase, ToolCall, Turn
from voiceregress.schema.contracts import Observation

NOW = datetime(2026, 12, 30, 10, tzinfo=UTC)
CLIP = {"file": "clips/a.wav", "sha256": "ab" * 32, "sample_rate": 16000, "from_ms": 900, "to_ms": 990}
PRICE = {"check": "argument_said", "tool": "confirm", "argument": "total"}


def then_case(*checks: dict[str, Any], said: str = "It's 1,450 rupees.", event_seq: int = 5) -> TestCase:
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "then",
            "mode": "audio_then_agent",
            "origin": {"call_id": "call-1", "rule": "argument_said", "event_seq": event_seq},
            "started_at": "2026-12-18T15:44:24+05:00",
            "agent_inputs": {"goal": "dinner"},
            "history": [{"type": "turn", "speaker": "agent", "text": "What is the total?"}],
            "clip": CLIP,
            "caller_lines": [said],
            "expect": list(checks) or [PRICE],
        },
    )


def confirms(total: int) -> tuple[ToolCall, ...]:
    return (ToolCall(id="c1", name="confirm", arguments={"total": total}),)


# Judging


def test_a_mishearing_the_agent_acts_on_fails_and_says_what_was_heard():
    seen = Observation(heard="It's 1,750 rupees.", tool_calls=confirms(1750))
    assert judge(then_case(), seen) == [
        'after hearing "It\'s 1,750 rupees.": confirm was called with total = 1750, which the caller had not said'
    ]


def test_the_agent_is_judged_against_what_the_caller_said_not_what_was_heard():
    """Judged against what was heard, the agent's 1750 would pass: it is what it was told."""
    assert judge(then_case(), Observation(heard="It's 1,450 rupees.", tool_calls=confirms(1450))) == []
    assert judge(then_case(), Observation(heard="It's 1,750 rupees.", tool_calls=confirms(1750)))


def test_an_agent_that_asks_again_passes():
    assert judge(then_case(), Observation(heard="It's 1,750 rupees.", said="Sorry, how much was it?")) == []


def test_hearing_checks_are_judged_on_what_was_heard_and_the_agent_on_its_step():
    case = then_case({"check": "heard_number", "number": 1450}, PRICE)
    assert judge(case, Observation(heard="It's 1,750 rupees.", said="Sorry, how much?")) == [
        'heard "It\'s 1,750 rupees.", which does not hold the number 1450'
    ]
    assert len(judge(case, Observation(heard="It's 1,750 rupees.", tool_calls=confirms(1750)))) == 2


def test_hearing_nothing_fails_and_the_agent_is_not_judged():
    assert judge(then_case(), Observation(heard=" ")) == ["the recogniser heard nothing"]


def test_an_agent_that_did_nothing_fails():
    assert judge(then_case(), Observation(heard="It's 1,450 rupees.")) == [
        'after hearing "It\'s 1,450 rupees.": the agent said nothing and called no tool'
    ]


def test_a_number_said_in_the_history_still_counts():
    case = then_case().model_copy(update={"history": [Turn(speaker="caller", text="It was 1,750 last time.")]})
    assert judge(case, Observation(heard="It's 1,750 rupees.", tool_calls=confirms(1750))) == []


# The driver


class Listen:
    mode = "audio"

    def __init__(self, seen: Observation, blockers: tuple[str, ...] = ()):
        self.seen, self._blockers, self.cases, self.targets = seen, list(blockers), [], []

    def blockers(self, case, target):
        self.cases.append(case)
        self.targets.append(target)
        return self._blockers

    async def run(self, case, target):
        self.cases.append(case)
        self.targets.append(target)
        return self.seen


class Answer(Listen):
    mode = "transcript"


def recogniser(inputs, started_at):
    return "stt"


def agent(inputs, started_at):
    return "agent"


def test_the_driver_has_its_own_mode():
    assert ThenAgentDriver(Listen(Observation()), recogniser, Answer(Observation())).mode == "audio_then_agent"


async def test_what_was_heard_is_the_agents_caller_line():
    listen = Listen(Observation(heard="It's 1,750 rupees.", model="stt-1"))
    answer = Answer(Observation(said="Confirmed.", tool_calls=confirms(1750), model="llm-1"))
    case = then_case({"check": "heard_number", "number": 1450}, PRICE)
    seen = await ThenAgentDriver(listen, recogniser, answer).run(case, agent)
    assert seen == Observation(
        heard="It's 1,750 rupees.", said="Confirmed.", tool_calls=confirms(1750), model="stt-1 -> llm-1", error=None
    )
    heard, told = listen.cases[0], answer.cases[0]
    assert (heard.mode, heard.clip, heard.caller_lines) == ("audio", case.clip, case.caller_lines)
    assert [c.check for c in heard.expect] == ["heard_number"]
    assert (told.mode, told.clip, told.caller_lines) == ("transcript", None, ["It's 1,750 rupees."])
    assert (told.history, told.agent_inputs, told.started_at) == (case.history, case.agent_inputs, case.started_at)
    assert [c.check for c in told.expect] == ["argument_said"]
    assert (listen.targets, answer.targets) == ([recogniser], [agent])


async def test_a_recogniser_that_cannot_run_stops_there():
    answer = Answer(Observation(said="x"))
    driver = ThenAgentDriver(Listen(Observation(error="503", model="stt-1")), recogniser, answer)
    seen = await driver.run(then_case(), agent)
    assert seen.error == "the recogniser: 503"
    assert answer.cases == []


async def test_an_agent_that_cannot_run_keeps_what_was_heard():
    driver = ThenAgentDriver(Listen(Observation(heard="It's")), recogniser, Answer(Observation(error="timeout")))
    seen = await driver.run(then_case(), agent)
    assert (seen.heard, seen.error) == ("It's", 'the agent: timeout (after hearing "It\'s")')


async def test_hearing_nothing_does_not_run_the_agent():
    answer = Answer(Observation(said="x"))
    seen = await ThenAgentDriver(Listen(Observation(heard="  ")), recogniser, answer).run(then_case(), agent)
    assert (seen.error, seen.said, answer.cases) == (None, "", [])
    assert judge(then_case(), seen) == ["the recogniser heard nothing"]


def test_both_sides_are_checked_before_anything_runs():
    listen, answer = Listen(Observation(), ("there is no clip a.wav",)), Answer(Observation(), ("no tool confirm",))
    driver = ThenAgentDriver(listen, recogniser, answer)
    assert driver.blockers(then_case(), agent) == ["there is no clip a.wav", "no tool confirm"]
    assert (listen.cases[0].mode, answer.cases[0].mode) == ("audio", "transcript")
    assert (listen.targets, answer.targets) == ([recogniser], [agent])


# Running and approval


@pytest.fixture
def call(call_data):
    return parse(CallRecord, call_data)


async def no_wait(_seconds):
    return None


class Slow:
    def __init__(self, seen):
        self.mode, self._seen, self.open, self.most = "audio_then_agent", seen, 0, 0

    def blockers(self, case, target):
        return []

    async def run(self, case, target):
        self.open += 1
        self.most = max(self.most, self.open)
        await asyncio.sleep(0.02)
        self.open -= 1
        return self._seen


async def test_they_run_one_at_a_time(call):
    approved = approve(call, then_case(), "Saif", NOW, listened=True)
    driver = Slow(Observation(heard="It's 1,450 rupees.", tool_calls=confirms(1450)))
    result = await run_case(approved, driver, target=None, repeat=3, interval=0.0, sleep=no_wait)
    assert (driver.most, result.passed) == (1, 3)


async def test_an_error_is_retried_and_a_wrong_answer_is_not(call):
    approved = approve(call, then_case(), "Saif", NOW, listened=True)
    wrong = Observation(heard="It's 1,750 rupees.", tool_calls=confirms(1750))

    class Flaky(Slow):
        def __init__(self, *seen):
            super().__init__(None)
            self.queue, self.runs = list(seen), 0

        async def run(self, case, target):
            self.runs += 1
            return self.queue.pop(0)

    driver = Flaky(Observation(error="the recogniser: 503"), wrong)
    result = await run_case(approved, driver, target=None, retries=2, sleep=no_wait)
    assert (driver.runs, result.passed, len(result.failures), result.errors) == (2, 0, 1, [])


def test_verify_judges_the_line_as_heard_and_the_agents_reply_on_the_call(call):
    """On the call, line 5 was heard as 1,750 and the agent confirmed 1750 (event 6)."""
    assert verify(call, then_case()) == [
        "after hearing 'It’s 1,750 rupees.': confirm was called with total = 1750, which the caller had not said"
    ]
    assert verify(call, then_case(said="It's 1,750 rupees.")) == []


def test_verify_needs_the_line_the_agent_answered(call):
    with pytest.raises(ApprovalError, match="not a caller line"):
        verify(call, then_case(event_seq=6))
    with pytest.raises(ApprovalError, match="went on"):
        verify(call, then_case(event_seq=4))  # the caller said line 5 before the agent answered


def test_approval_needs_someone_who_listened(call):
    with pytest.raises(ApprovalError, match="listen"):
        approve(call, then_case(), "Saif", NOW)
    approved = approve(call, then_case(), "Saif", NOW, listened=True)
    assert is_approved(approved)
    unheard = approved.model_copy(update={"approval": approved.approval.model_copy(update={"listened": None})})
    assert not is_approved(unheard)
    result = asyncio.run(run_case(unheard, driver=None, target=None))
    assert result.errors == ["not approved: the approval does not say the clip was listened to"]


# Drafting (review of Milestone 24: the rules see the line as it was said)


def rules_on(call, event_seq, said, *rules):
    from voiceregress.regression.draft import follow_findings

    return follow_findings(call, event_seq, said, rules)


MINUTES = ArgumentSaid("confirm", "minutes", "minutes")
TOTAL = ArgumentSaid("confirm", "total")


def draft_then(call, event_seq, said, *rules, heard=None, number=None):
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    found = rules_on(call, event_seq, said, *(rules or (MINUTES,)))
    return draft_audio(call, event_seq, said=said, heard=heard, number=number, clip=AudioClip(**CLIP), then=found)


def test_as_said_changes_only_that_line(call):
    from voiceregress.regression.draft import as_said

    corrected = as_said(call, 5, "It's 1,450 rupees.")
    assert [e.text for e in corrected.events if e.seq == 5] == ["It's 1,450 rupees."]
    assert corrected.events[:4] == call.events[:4] and corrected.events[5:] == call.events[5:]
    assert call.events[4].text == "It’s 1,750 rupees."  # the call itself is unchanged


def test_a_draft_follows_the_line_into_the_agents_reply(call):
    case = draft_then(call, 5, "It's 1,450 rupees.")
    assert (case.mode, case.test_id) == ("audio_then_agent", "call-1-5-then")
    assert (case.origin.event_seq, case.origin.rule) == (5, "argument_said")
    assert [s.type for s in case.history] == ["turn", "tool_call", "tool_result", "turn"]  # up to line 4
    assert case.caller_lines == ["It's 1,450 rupees."]
    assert [(c.check, c.argument) for c in case.expect] == [("argument_said", "minutes")]
    assert (case.agent_inputs, case.started_at) == (call.agent_inputs, call.started_at)
    assert verify(call, case)  # the agent confirmed 45 minutes, which nobody said
    with_hearing = draft_then(call, 5, "It's 1,450 rupees.", heard="1,?450", number=1450)
    assert [c.check for c in with_hearing.expect] == ["heard", "heard_number", "argument_said"]


def test_an_agent_that_did_what_it_misheard_is_found(call):
    """The call heard 1,750 and the agent confirmed 1750: no rule sees a problem in the call as heard, but with the
    line as the caller said it the total was never said."""
    assert TOTAL.check(call) == []
    case = draft_then(call, 5, "It's 1,450 rupees.", TOTAL)
    assert [(c.check, c.argument) for c in case.expect] == [("argument_said", "total")]
    assert verify(call, case) == [
        "after hearing 'It’s 1,750 rupees.': confirm was called with total = 1750, which the caller had not said"
    ]


def test_every_problem_in_the_first_step_is_a_check_once(call):
    case = draft_then(call, 5, "It's 1,450 rupees.", MINUTES, TOTAL, MINUTES)
    assert [c.argument for c in case.expect] == ["minutes", "total"]
    assert case.description == "; ".join(
        dict.fromkeys(f.message for f in rules_on(call, 5, "It's 1,450 rupees.", MINUTES, TOTAL) if f.event_seq == 6)
    )


def test_a_draft_needs_a_problem_in_the_agents_first_step_after_the_line(call):
    from voiceregress.regression.draft import DraftError

    with pytest.raises(DraftError, match="no rule finds a problem in the agent's first step after event 8"):
        draft_then(call, 8, "40 minutes.")  # the confirm after it uses the 40 minutes said
    with pytest.raises(DraftError, match="went on"):
        draft_then(call, 4, "Let me see.")


def test_a_problem_in_a_later_step_is_not_one_of_the_checks(call_data):
    call_data["events"][5:5] = [
        {"type": "tool_call", "seq": 0, "offset_ms": 1050, "id": "t9", "name": "look_up", "arguments": {}},
        {"type": "tool_result", "seq": 0, "offset_ms": 1100, "call_id": "t9", "ok": True, "content": "x"},
    ]
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    from voiceregress.regression.draft import DraftError

    with pytest.raises(DraftError, match="first step after event 5"):  # the confirm comes after a tool's result
        draft_then(parse(CallRecord, call_data), 5, "x")


def test_a_draft_refuses_a_result_that_came_after_the_line(call_data):
    """look_up's result moved after the agent's reply to line 5: the history would hold a call with no result."""
    from voiceregress.regression.draft import DraftError

    late = call_data["events"].pop(2)
    call_data["events"].insert(5, {**late, "offset_ms": 1205})
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    line = next(e.seq for e in call.events if getattr(e, "text", "") == "It’s 1,750 rupees.")
    with pytest.raises(DraftError, match="look_up"):
        draft_then(call, line, "It's 1,450 rupees.")


def test_verify_needs_the_agents_step_to_fail_on_the_call_not_only_the_hearing(call):
    """A hearing result must not stand in for the decision (ADR-08): then it is an audio test."""
    case = then_case({"check": "heard_number", "number": 1450}, PRICE, said="It's 1,750 rupees.")
    assert verify(call, case) == []
    with pytest.raises(ApprovalError, match="passes on the original call"):
        approve(call, case, "Saif", NOW, listened=True)


def test_verify_judges_the_words_the_agent_said_on_the_call(call_data):
    words = {"type": "turn", "seq": 0, "offset_ms": 1100, "speaker": "agent", "text": "So that is 1750."}
    call_data["events"].insert(5, words)
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    case = then_case({"check": "not_said", "pattern": "1750"})
    assert verify(parse(CallRecord, call_data), case) == [
        "after hearing 'It’s 1,750 rupees.': the agent said '1750' and must not"
    ]


def test_verify_refuses_a_line_the_agent_never_answered_or_its_code_answered_first(call_data):
    from voiceregress.regression.draft import DraftError, answer_to

    call_data["events"].append({"type": "turn", "seq": 11, "offset_ms": 3000, "speaker": "caller", "text": "Bye."})
    with pytest.raises(DraftError, match="did not answer"):
        answer_to(parse(CallRecord, call_data), 11)
    note = {"type": "note", "seq": 0, "offset_ms": 1000, "role": "system", "text": "Total checked."}
    call_data["events"].insert(5, note)
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    with pytest.raises(DraftError, match="note"):
        answer_to(parse(CallRecord, call_data), 5)


# Re-review of Milestone 24


def asking_call(call_data):
    """The agent asks which dish; the call heard "pickup"; the agent asks again, as it should."""
    call_data["events"] = [
        {"type": "turn", "seq": 1, "offset_ms": 0, "speaker": "agent", "text": "Which dish would you like?"},
        {"type": "turn", "seq": 2, "offset_ms": 900, "speaker": "caller", "text": "The chicken pickup."},
        {"type": "turn", "seq": 3, "offset_ms": 1200, "speaker": "agent", "text": "Sorry, which dish was it?"},
    ]
    return parse(CallRecord, call_data)


def test_an_agent_that_asks_again_after_a_mishearing_is_not_a_problem(call_data):
    """Only numbers the caller said are judged on the line as said; asking again is judged on the call as it went."""
    from voiceregress.evaluation.rules import build_rule
    from voiceregress.regression.draft import DraftError

    call = asking_call(call_data)
    asked = build_rule({"rule": "asked_again", "question": "which dish", "answer": "tikka"})
    assert rules_on(call, 2, "The chicken tikka.", asked) == []
    with pytest.raises(DraftError, match="no rule finds a problem"):
        draft_then(call, 2, "The chicken tikka.", asked)


def test_a_rule_that_finds_a_problem_in_the_call_as_it_went_still_counts(call_data):
    from voiceregress.evaluation.rules import build_rule

    call = asking_call(call_data)
    never = build_rule({"rule": "never_say", "pattern": "sorry"})
    case = draft_then(call, 2, "The chicken tikka.", never)
    assert [c.check for c in case.expect] == ["not_said"]


def test_verify_of_an_empty_line_still_needs_the_agents_step_to_fail(call_data):
    call_data["events"][4]["text"] = ""
    case = then_case(PRICE, said="It's 1,750 rupees.")  # the agent's 1750 was said: its step passes
    assert verify(parse(CallRecord, call_data), case) == []


def test_a_result_right_after_the_line_is_refused_as_late(call_data):
    from voiceregress.regression.draft import DraftError

    late = call_data["events"].pop(2)
    call_data["events"].insert(4, {**late, "offset_ms": 995})  # look_up's result, right after line 5
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    line = next(e.seq for e in call.events if getattr(e, "text", "") == "It’s 1,750 rupees.")
    with pytest.raises(DraftError, match="result of look_up came after"):
        draft_then(call, line, "It's 1,450 rupees.")


def test_a_call_with_no_result_before_the_line_drafts_as_draft_does(call_data):
    """Changed test (reason): the final review found that refusing it blocked LiveKit records that replay right
    (LiveKit leaves out a call with no result, on the call and in the replay); plain draft accepts the same history."""
    del call_data["events"][2]  # look_up never answered
    for i, event in enumerate(call_data["events"]):
        event["seq"] = i + 1
    call = parse(CallRecord, call_data)
    line = next(e.seq for e in call.events if getattr(e, "text", "") == "It’s 1,750 rupees.")
    assert draft_then(call, line, "It's 1,450 rupees.").mode == "audio_then_agent"


def test_verify_of_an_empty_line_shows_why_the_agents_step_failed(call_data):
    call_data["events"][4]["text"] = ""
    assert verify(parse(CallRecord, call_data), then_case()) == [
        "the recogniser heard nothing",
        "after hearing nothing: confirm was called with total = 1750, which the caller had not said",
    ]
