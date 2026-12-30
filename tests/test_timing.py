"""Milestone 25: how long the agent took to answer, and where it was cut off, from the turns' speaking times."""

from typing import Any

from voiceregress.evaluation.timing import CutOff, Reply, cut_offs, replies
from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord


def turn(speaker: str, text: str, at: int, spoke: tuple[int, int] | None = None, **fields: Any) -> dict[str, Any]:
    times = {} if spoke is None else {"spoke_from_ms": spoke[0], "spoke_to_ms": spoke[1]}
    return {"type": "turn", "offset_ms": at, "speaker": speaker, "text": text, **times, **fields}


def call(*events: dict[str, Any]) -> CallRecord:
    return parse(
        CallRecord,
        {
            "schema_version": 1,
            "call_id": "c",
            "source": {"framework": "livekit", "agent_name": "a", "importer": "t"},
            "started_at": "2026-12-30T10:00:00Z",
            "ended_at": "2026-12-30T10:01:00Z",
            "events": [{**e, "seq": n} for n, e in enumerate(events, 1)],
        },
    )


# The scripted interruption call (research.md), its turns as imported.
CALL = call(
    turn("agent", "Hello, I would like to place a delivery order.", 10665, (12610, 15480)),
    turn("caller", "Khan, how can I help you? Yes. We have that.", 20207, (14790, 19630)),
    turn("agent", "What do you have that is spicy?", 20216, (22170, 27960), interrupted=True),
    turn("caller", "Okay. What is the delivery address?", 28108, (24340, 27530)),
    turn("agent", "My delivery address is House 12,", 28116, (32420, 37710), interrupted=True),
    turn("caller", "Got it. Your total is 2,200 rupees.", 44205, (34540, 43630)),
    {"type": "tool_call", "offset_ms": 45186, "id": "x", "name": "end_call", "arguments": {}},
)


def test_a_reply_is_timed_from_the_end_of_the_callers_speech():
    assert replies(CALL) == [Reply(event_seq=3, after_ms=2540), Reply(event_seq=5, after_ms=4890)]


def test_a_cut_off_says_how_far_into_the_turn_the_caller_began():
    assert cut_offs(CALL) == [CutOff(event_seq=3, into_ms=2170), CutOff(event_seq=5, into_ms=2120)]


def test_tool_calls_between_the_caller_and_the_reply_do_not_stop_the_measure():
    tools = [
        {"type": "tool_call", "offset_ms": 2, "id": "t", "name": "look_up", "arguments": {}},
        {"type": "tool_result", "offset_ms": 3, "call_id": "t", "ok": True, "content": "x"},
    ]
    record = call(turn("caller", "Hi", 1, (0, 1000)), *tools, turn("agent", "Hello", 4, (3000, 4000)))
    assert replies(record) == [Reply(event_seq=4, after_ms=2000)]


def test_no_reply_is_measured_across_a_note_another_agent_turn_or_missing_times():
    note = {"type": "note", "offset_ms": 2, "role": "developer", "text": "Ask again."}
    assert replies(call(turn("caller", "Hi", 1, (0, 1000)), note, turn("agent", "Hello?", 3, (3000, 4000)))) == []
    two = call(
        turn("caller", "Hi", 1, (0, 1000)), turn("agent", "One", 2, (1500, 2000)), turn("agent", "Two", 3, (2500, 3000))
    )
    assert replies(two) == [Reply(event_seq=2, after_ms=500)]
    assert replies(call(turn("caller", "Hi", 1), turn("agent", "Hello", 2, (3000, 4000)))) == []
    assert replies(call(turn("caller", "Hi", 1, (0, 1000)), turn("agent", "Hello", 2))) == []
    assert replies(call(turn("agent", "Hello", 1, (0, 1000)))) == []


def test_an_agent_that_began_before_the_caller_stopped_has_a_negative_reply():
    record = call(turn("caller", "Hi there", 1, (0, 2000)), turn("agent", "Hello", 2, (1600, 3000)))
    assert replies(record) == [Reply(event_seq=2, after_ms=-400)]


def test_a_cut_off_without_a_caller_inside_it_has_no_distance():
    alone = call(turn("agent", "Hello", 1, (1000, 3000), interrupted=True))
    assert cut_offs(alone) == [CutOff(event_seq=1, into_ms=None)]
    untimed = call(turn("agent", "Hello", 1, interrupted=True), turn("caller", "Hi", 2, (2000, 2500)))
    assert cut_offs(untimed) == [CutOff(event_seq=1, into_ms=None)]
    before = call(turn("agent", "Hello", 1, (1000, 3000), interrupted=True), turn("caller", "Hi", 2, (500, 2500)))
    assert cut_offs(before) == [CutOff(event_seq=1, into_ms=None)]  # already speaking when the agent began
    after = call(turn("agent", "Hello", 1, (1000, 3000), interrupted=True), turn("caller", "Hi", 2, (3500, 4000)))
    assert cut_offs(after) == [CutOff(event_seq=1, into_ms=None)]  # began after the agent had stopped


def test_only_the_next_caller_turn_is_the_one_that_cut_in():
    record = call(
        turn("agent", "Hello", 1, (1000, 5000), interrupted=True),
        turn("agent", "Still here?", 2, (6000, 7000)),
        turn("caller", "Yes", 3, (6500, 7500)),
    )
    assert cut_offs(record) == [CutOff(event_seq=1, into_ms=None)]


def test_an_agent_turn_next_is_never_the_caller_cutting_in():
    record = call(
        turn("agent", "Hello", 1, (1000, 5000), interrupted=True),
        turn("agent", "Sorry, go on", 2, (2000, 3000)),
    )
    assert cut_offs(record) == [CutOff(event_seq=1, into_ms=None)]


def test_a_turn_that_was_not_cut_off_is_not_listed():
    assert cut_offs(call(turn("agent", "Hello", 1, (0, 1000)), turn("caller", "Hi", 2, (500, 900)))) == []
