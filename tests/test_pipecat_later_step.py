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


# The recorder on a real Pipecat pipeline: its aggregators, and a model that answers through its own function calling.
async def a_recorded_call(tmp_path):
    import asyncio

    pytest.importorskip("pipecat")
    from pipecat.frames.frames import (
        EndFrame,
        FunctionCallFromLLM,
        LLMContextFrame,
        LLMFullResponseEndFrame,
        LLMFullResponseStartFrame,
        LLMTextFrame,
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.aggregators.llm_response_universal import (
        LLMContextAggregatorPair,
        LLMUserAggregatorParams,
    )
    from pipecat.services.llm_service import LLMService
    from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
    from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
    from pipecat.turns.user_turn_strategies import UserTurnStrategies

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    class Model(LLMService):
        """Response 1: words and two calls at once; response 2, once both answered: a booking; response 3: words."""

        def __init__(self):
            super().__init__()
            for name in ("check", "note", "book"):
                self.register_function(name, self._tool)

        async def _tool(self, params):
            await asyncio.sleep(0.5)  # a tool takes a moment; the caller's turn has ended by then, as on a call
            await params.result_callback({"ok": True})

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if not isinstance(frame, LLMContextFrame):
                await self.push_frame(frame, direction)
                return
            messages = frame.context.get_messages()
            answered = {
                m.get("tool_call_id") for m in messages if m.get("role") == "tool" and m.get("content") != "IN_PROGRESS"
            }
            await self.push_frame(LLMFullResponseStartFrame())
            if messages[-1].get("role") == "user":
                await self.push_frame(LLMTextFrame("Let me check."))
                await self.run_function_calls(
                    [
                        FunctionCallFromLLM("check", "c1", {"day": "Friday"}, frame.context),
                        FunctionCallFromLLM("note", "c2", {"minutes": 45}, frame.context),
                    ]
                )
            elif {"c1", "c2"} <= answered and "c3" not in answered:
                await self.run_function_calls([FunctionCallFromLLM("book", "c3", {"hour": 16}, frame.context)])
            elif "c3" in answered:
                await self.push_frame(LLMTextFrame("Booked."))
            await self.push_frame(LLMFullResponseEndFrame())

    rec = CallRecorder(tmp_path, agent_name="clinic")
    turns = UserTurnStrategies(
        start=[VADUserTurnStartStrategy()], stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.2)]
    )
    pair = LLMContextAggregatorPair(
        LLMContext(messages=[{"role": "system", "content": "Book cleanings."}]),
        user_params=LLMUserAggregatorParams(user_turn_strategies=turns),
    )
    task = PipelineTask(Pipeline([pair.user(), Model(), pair.assistant()]), params=PipelineParams(), observers=[rec])

    async def caller():
        await asyncio.sleep(0.3)
        await task.queue_frames([VADUserStartedSpeakingFrame()])
        await asyncio.sleep(0.5)
        await task.queue_frames(
            [TranscriptionFrame("A cleaning on Friday at 3.", "u", "now"), VADUserStoppedSpeakingFrame()]
        )
        await asyncio.sleep(3.0)
        await task.queue_frames([EndFrame()])

    await asyncio.wait_for(asyncio.gather(PipelineRunner(handle_sigint=False).run(task), caller()), 30)
    return RecordingSource().load(rec.folder)


async def test_the_pipecat_recorder_numbers_the_models_responses(tmp_path):
    call = await a_recorded_call(tmp_path)
    steps = [
        (e.type, getattr(e, "id", None) or getattr(e, "text", ""), getattr(e, "response", None)) for e in call.events
    ]
    agent = [s for s in steps if s[0] == "tool_call" or (s[0] == "turn" and s[1] != "A cleaning on Friday at 3.")]
    assert sorted(agent, key=lambda s: str(s[1])) == sorted(
        [
            ("tool_call", "c1", 1),
            ("tool_call", "c2", 1),
            ("turn", "Let me check.", 1),
            ("tool_call", "c3", 2),
            ("turn", "Booked.", 3),
        ],
        key=lambda s: str(s[1]),
    ), steps


async def test_a_later_step_of_a_recorded_pipecat_call_drafts_and_verifies(tmp_path):
    call = await a_recorded_call(tmp_path)
    case = draft(call, BOOK.check(call)[0])
    assert [s.type for s in case.already_done or []] == ["turn", "tool_call", "tool_call", "tool_result", "tool_result"]
    assert verify(call, case)
    parallel = draft(call, NOTE.check(call)[0])
    assert parallel.already_done is None and verify(call, parallel)


# The recorder's numbering, frame by frame.
async def frames(tmp_path, *steps):
    """``steps``: frames to show the recorder, or lists of messages (a context passing)."""
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.observers.base_observer import FramePushed
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.frame_processor import FrameDirection

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    rec = CallRecorder(tmp_path, agent_name="clinic")
    context = LLMContext(messages=[])
    for step in steps:
        if isinstance(step, list):
            context.set_messages(step)
            step = LLMContextFrame(context=context)
        await rec.on_push_frame(FramePushed(None, None, step, FrameDirection.DOWNSTREAM, 0))
    await rec.cleanup()
    return [
        (e.type, getattr(e, "id", None) or getattr(e, "text", None), getattr(e, "response", None))
        for e in RecordingSource().load(rec.folder).events
    ]


SYS = {"role": "system", "content": "Book cleanings."}
ASK = {"role": "user", "content": "Friday at 3."}


def start():
    from pipecat.frames.frames import LLMFullResponseStartFrame

    return LLMFullResponseStartFrame()


def words(text):
    from pipecat.frames.frames import LLMTextFrame

    return LLMTextFrame(text)


def in_progress(call_id):
    from pipecat.frames.frames import FunctionCallInProgressFrame

    return FunctionCallInProgressFrame(function_name="check", tool_call_id=call_id, arguments={})


def said(text):
    return {"role": "assistant", "content": text}


def called(call_id):
    return {
        "role": "assistant",
        "tool_calls": [{"id": call_id, "type": "function", "function": {"name": "check", "arguments": "{}"}}],
    }


async def test_a_broadcasts_copy_of_a_response_start_counts_once(tmp_path):
    first = start()
    copy = start()
    copy.broadcast_sibling_id = first.id
    got = await frames(tmp_path, first, copy, words("Hello."), [SYS, ASK, said("Hello.")])
    assert got[-1] == ("turn", "Hello.", 1)


async def test_words_no_response_spoke_have_no_number(tmp_path):
    got = await frames(tmp_path, start(), words("Let me check."), [SYS, ASK, said("Please hold.")])
    assert got[-1] == ("turn", "Please hold.", None)  # said by the agent's code, not the model


async def test_words_a_response_spoke_but_never_kept_are_not_a_later_ones(tmp_path):
    booked, okay = said("Booked."), said("Okay.")  # Pipecat's context keeps its message objects
    got = await frames(
        tmp_path,
        start(),
        words("Okay."),  # response 1, cut before its words were kept
        start(),
        words("Booked."),
        [SYS, ASK, booked],
        start(),
        words("Okay."),
        [SYS, ASK, booked, okay],
    )
    assert got[-2:] == [("turn", "Booked.", 2), ("turn", "Okay.", 3)]


async def test_a_call_keeps_the_response_it_ran_in(tmp_path):
    got = await frames(
        tmp_path,
        start(),
        in_progress("c1"),
        start(),
        in_progress("c1"),  # a copy of its in-progress frame, later
        [SYS, ASK, called("c1")],
    )
    assert got[-1] == ("tool_call", "c1", 1)


def test_a_records_response_that_is_not_a_count_is_left_out(tmp_path):
    import json

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    rec = CallRecorder(tmp_path, agent_name="clinic")
    path = rec.folder
    import asyncio

    asyncio.run(rec.cleanup())
    lines = [
        {
            "id": f"i{n}",
            "type": "message",
            "role": "assistant",
            "content": [f"line {n}"],
            "created_at": 1797933500.0 + n,
            "response": value,
        }
        for n, value in enumerate([0, "2", True, 2.0, 3])
    ]
    (path / "events.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    events = RecordingSource().load(path).events
    assert [e.response for e in events] == [None, None, None, None, 3]


def test_a_note_between_responses_is_in_what_the_model_had_read():
    note = {"type": "note", "offset_ms": 1650, "role": "developer", "text": "Tell the caller the price."}
    call = pipecat_call()
    data = call.model_dump(mode="json", exclude_none=True)
    data["events"].insert(6, {**note, "seq": 0})  # after both results, before response 2's words
    for i, e in enumerate(data["events"], 1):
        e["seq"] = i
    noted = parse(CallRecord, data)
    case = draft(noted, BOOK.check(noted)[0])
    assert [s.type for s in case.already_done or []][-1] == "note"
