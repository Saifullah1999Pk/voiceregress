"""Milestone 28: a later step of a reply recorded on Pipecat. Pipecat's context keeps each parallel tool call as its own
message and a reply's words after its calls and results; the recorder numbers the model's responses, and `draft` uses
the numbers to find the failing step and what came before it."""

from typing import Any

import pytest

from voiceregress.evaluation.rules import ArgumentSaid
from voiceregress.regression.approval import verify
from voiceregress.regression.draft import DraftError, draft
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord


def event(kind: str, at: int, **fields: Any) -> dict[str, Any]:
    return {"type": kind, "offset_ms": at, **fields}


def pipecat_call(numbered: bool = True, **changes: Any) -> CallRecord:
    """The order Pipecat's context keeps: response 2's calls and their results, then its words; then response 3."""

    def n(response: int) -> dict[str, int]:
        return {"response": response} if numbered else {}

    events = [
        event("turn", 0, speaker="agent", text="North Clinic, hello.", **n(1)),
        event("turn", 1000, speaker="caller", text="A cleaning on Friday at 3, please."),
        event("tool_call", 1500, id="c1", name="check", arguments={"day": "Friday"}, **n(2)),
        event("tool_result", 1600, call_id="c1", ok=True, content="free at 3 and 4"),
        event("tool_call", 1500, id="c2", name="note", arguments={"minutes": 45}, **n(2)),
        event("tool_result", 1600, call_id="c2", ok=True, content="noted"),
        event("turn", 1700, speaker="agent", text="Let me check.", **n(2)),
        event("tool_call", 2500, id="c3", name="book", arguments={"hour": 16}, **n(3)),
        event("tool_result", 2600, call_id="c3", ok=True, content="booked"),
    ]
    for key, value in changes.items():
        events[int(key)].update(value)
    return parse(
        CallRecord,
        {
            "schema_version": 1,
            "call_id": "p1",
            "source": {"framework": "pipecat", "agent_name": "clinic", "importer": "t"},
            "started_at": "2026-12-30T10:00:00Z",
            "ended_at": "2026-12-30T10:01:00Z",
            "events": [{**e, "seq": i} for i, e in enumerate(events, 1)],
            "steps_in_order": False,
        },
    )


BOOK = ArgumentSaid("book", "hour")  # 16 was never said
NOTE = ArgumentSaid("note", "minutes")  # 45 was never said


def test_an_event_keeps_the_response_it_came_from():
    call = pipecat_call()
    assert [getattr(e, "response", None) for e in call.events] == [1, None, 2, None, 2, None, 2, 3, None]
    with pytest.raises(SchemaError, match="response"):
        pipecat_call(**{"0": {"response": 0}})


def test_a_finding_in_a_later_response_drafts_what_the_model_saw_before_it():
    call = pipecat_call()
    case = draft(call, BOOK.check(call)[0])
    # response 2 as the model gave it: its words, its two calls, then their results (Pipecat's context keeps the words
    # after the results, which would leave the model's own words as the last thing it read)
    assert [s.type for s in case.already_done or []] == ["turn", "tool_call", "tool_call", "tool_result", "tool_result"]
    assert case.caller_lines == ["A cleaning on Friday at 3, please."]
    assert verify(call, case)  # its own response, the booking at 16, fails on the call


def test_a_finding_on_a_parallel_call_is_its_responses_first_step():
    call = pipecat_call()
    case = draft(call, NOTE.check(call)[0])
    assert case.already_done is None
    assert verify(call, case)


def test_the_step_judged_on_the_call_is_the_whole_response():
    from voiceregress.regression.draft import recorded_response

    call = pipecat_call()
    first = recorded_response(call, 5)  # the note call, in response 2
    assert ([c.id for c in first.tool_calls], first.said) == (["c1", "c2"], "Let me check.")
    second = recorded_response(call, 8)
    assert ([c.id for c in second.tool_calls], second.said) == (["c3"], "")


def test_a_pipecat_record_without_numbers_still_refuses_a_later_step():
    call = pipecat_call(numbered=False)
    with pytest.raises(DraftError, match="order"):
        draft(call, BOOK.check(call)[0])


def test_a_reply_with_an_agent_event_without_a_number_keeps_the_old_rule():
    call = pipecat_call(**{"6": {"response": None}})  # the words lost their number
    with pytest.raises(DraftError, match="order"):
        draft(call, BOOK.check(call)[0])


def test_an_earlier_response_that_ended_with_words_cannot_be_replayed():
    """The tools in response 2, its words alone as response 3, the booking in response 4: before the booking the model
    had read only its own words, with no tool's result or note to answer."""
    words_only = pipecat_call(**{"6": {"response": 3}, "7": {"response": 4}})
    with pytest.raises(DraftError, match="result or a note"):
        draft(words_only, BOOK.check(words_only)[0])
