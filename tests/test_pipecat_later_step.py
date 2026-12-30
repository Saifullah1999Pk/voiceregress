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
    """Pipecat's context order, and the model request (counted from 1) at which each event first was in it: the caller
    at request 1; response 1's calls, their results (filled before request 2) and its words (kept last) at 2; the
    booking that response 2 made and its result at 3."""

    def at(request: int) -> dict[str, int]:
        return {"seen_at": request} if numbered else {}

    events = [
        event("turn", 1000, speaker="caller", text="A cleaning on Friday at 3, please.", **at(1)),
        event("tool_call", 1500, id="c1", name="check", arguments={"day": "Friday"}, **at(2)),
        event("tool_result", 1600, call_id="c1", ok=True, content="free at 3 and 4", **at(2)),
        event("tool_call", 1500, id="c2", name="note", arguments={"minutes": 45}, **at(2)),
        event("tool_result", 1600, call_id="c2", ok=True, content="noted", **at(2)),
        event("turn", 1700, speaker="agent", text="Let me check.", **at(2)),
        event("tool_call", 2500, id="c3", name="book", arguments={"hour": 16}, **at(3)),
        event("tool_result", 2600, call_id="c3", ok=True, content="booked", **at(3)),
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


def test_an_event_keeps_the_request_it_was_first_seen_at():
    call = pipecat_call()
    assert [e.seen_at for e in call.events] == [1, 2, 2, 2, 2, 2, 3, 3]
    with pytest.raises(SchemaError, match="seen_at"):
        pipecat_call(**{"0": {"seen_at": 0}})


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
    first = recorded_response(call, 4)  # the note call, made by request 1
    assert ([c.id for c in first.tool_calls], first.said) == (["c1", "c2"], "Let me check.")
    second = recorded_response(call, 7)
    assert ([c.id for c in second.tool_calls], second.said) == (["c3"], "")


def test_a_pipecat_record_without_numbers_still_refuses_a_later_step():
    call = pipecat_call(numbered=False)
    with pytest.raises(DraftError, match="order"):
        draft(call, BOOK.check(call)[0])


def test_a_reply_with_an_event_without_a_number_keeps_the_old_rule():
    call = pipecat_call(**{"5": {"seen_at": None}})  # the words lost their number
    with pytest.raises(DraftError, match="order"):
        draft(call, BOOK.check(call)[0])


def test_an_earlier_response_that_ended_with_words_cannot_be_replayed():
    """The answer to request 1 was words alone, and the booking answered request 2 with nothing after those words: no
    tool's result or note to answer. (The other calls come later in this variant.)"""
    later = {"seen_at": 5}
    words_only = pipecat_call(**{"1": later, "2": later, "3": later, "4": later})
    with pytest.raises(DraftError, match="result or a note"):
        draft(words_only, BOOK.check(words_only)[0])


def test_a_result_the_model_had_not_read_yet_is_not_already_done():
    """The note's result was filled only after request 2 (an async tool): the booking's request saw it in progress."""
    late = pipecat_call(**{"4": {"seen_at": 3}})
    with pytest.raises(DraftError, match="no result yet"):
        draft(late, BOOK.check(late)[0])


def test_a_note_right_after_the_callers_line_is_read_by_the_first_response():
    data = pipecat_call().model_dump(mode="json", exclude_none=True)
    data["events"].insert(
        1, {"type": "note", "seq": 0, "offset_ms": 1100, "role": "developer", "text": "Be brief.", "seen_at": 1}
    )
    for i, e in enumerate(data["events"], 1):
        e["seq"] = i
    noted = parse(CallRecord, data)
    case = draft(noted, NOTE.check(noted)[0])
    assert [s.type for s in case.already_done or []] == ["note"]


def test_an_agent_step_seen_at_the_first_request_came_from_no_response():
    """Said by the agent's code before the model was asked anything: no response made it, so no number is used."""
    first = pipecat_call(
        **{"1": {"seen_at": 1}, "2": {"seen_at": 1}, "3": {"seen_at": 1}, "4": {"seen_at": 1}, "5": {"seen_at": 1}}
    )
    with pytest.raises(DraftError, match="order"):  # the old rule: after c1's result, in a record out of order
        draft(first, NOTE.check(first)[0])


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
    # processors between the model and each aggregator, as a TTS and an output transport are on a call: a context's
    # first step does not go straight to the model
    from pipecat.processors.filters.identity_filter import IdentityFilter

    steps = [pair.user(), IdentityFilter(), Model(), IdentityFilter(), pair.assistant()]
    task = PipelineTask(Pipeline(steps), params=PipelineParams(), observers=[rec])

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


async def test_the_pipecat_recorder_numbers_the_requests_to_the_model(tmp_path):
    """Request 1 reads the caller; its answer (words, two calls) and their results are first seen at request 2; the
    booking and its result at 3; the last words at the call's end (the request that never came)."""
    call = await a_recorded_call(tmp_path)
    seen = {getattr(e, "id", None) or getattr(e, "call_id", None) or e.text: e.seen_at for e in call.events}
    assert seen == {
        "A cleaning on Friday at 3.": 1,
        "Let me check.": 2,
        "c1": 2,
        "c2": 2,
        "c3": 3,
        "Booked.": 4,
    }, [(e.type, e.seen_at) for e in call.events]


async def test_a_later_step_of_a_recorded_pipecat_call_drafts_and_verifies(tmp_path):
    call = await a_recorded_call(tmp_path)
    case = draft(call, BOOK.check(call)[0])
    assert [s.type for s in case.already_done or []] == ["turn", "tool_call", "tool_call", "tool_result", "tool_result"]
    assert verify(call, case)
    parallel = draft(call, NOTE.check(call)[0])
    assert parallel.already_done is None and verify(call, parallel)


# The recorder's numbering, frame by frame.
class Passed(list):
    """Messages passed on downstream by the assistant's aggregator: a write, not a request."""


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
        ends = (None, None)
        if isinstance(step, list):
            if isinstance(step, Passed):
                ends = (object(), object())  # the assistant's aggregator passing it on: no request
            context.set_messages(list(step))
            step = LLMContextFrame(context=context)
        await rec.on_push_frame(FramePushed(*ends, step, FrameDirection.DOWNSTREAM, 0))
    await rec.cleanup()
    call = RecordingSource().load(rec.folder)
    return [(e.type, getattr(e, "id", None) or getattr(e, "text", None), e.seen_at) for e in call.events], call


SYS = {"role": "system", "content": "Book cleanings."}
ASK = {"role": "user", "content": "Friday at 3."}


def said(text):
    return {"role": "assistant", "content": text}


async def test_each_request_numbers_what_it_first_shows_and_the_calls_end_is_the_next(tmp_path):
    hello, booked = said("Hello."), said("Booked.")
    got, _ = await frames(tmp_path, [SYS, ASK], [SYS, ASK, hello], [SYS, ASK, hello, booked])
    assert got == [("turn", "Friday at 3.", 1), ("turn", "Hello.", 2), ("turn", "Booked.", 3)]
    got, _ = await frames(tmp_path / "end", [SYS, ASK])
    assert got == [("turn", "Friday at 3.", 1)]


async def test_a_realtime_model_leaves_the_steps_unnumbered(tmp_path):
    from pipecat.frames.frames import LLMServiceMetadataFrame

    got, call = await frames(
        tmp_path, LLMServiceMetadataFrame(service_name="live", is_realtime_service=True), [SYS, ASK, said("Hello.")]
    )
    assert [g[2] for g in got] == [None, None]
    assert any("realtime" in gap for gap in call.gaps)


async def test_a_second_models_context_is_no_request_of_this_call(tmp_path):
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext

    other = LLMContextFrame(context=LLMContext(messages=[SYS, {"role": "user", "content": "Summarise."}]))
    hello = said("Hello.")
    got, _ = await frames(tmp_path, [SYS, ASK], other, [SYS, ASK, hello])
    assert got[-1] == ("turn", "Hello.", 2)


def test_a_records_seen_at_that_is_not_a_count_is_left_out(tmp_path):
    import asyncio
    import json

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    rec = CallRecorder(tmp_path, agent_name="clinic")
    asyncio.run(rec.cleanup())
    lines = [
        {
            "id": f"i{n}",
            "type": "message",
            "role": "assistant",
            "content": [f"line {n}"],
            "created_at": 1797933500.0 + n,
            "seen_at": value,
        }
        for n, value in enumerate([0, "2", True, 2.0, 3])
    ]
    (rec.folder / "events.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert [e.seen_at for e in RecordingSource().load(rec.folder).events] == [None, None, None, None, 3]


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


# Re-review of Milestone 28.
def answer_start(copy_of=None):
    from pipecat.frames.frames import LLMFullResponseStartFrame

    frame = LLMFullResponseStartFrame()
    if copy_of is not None:
        frame.broadcast_sibling_id = copy_of.id
    return frame


async def test_a_model_that_answers_without_a_request_leaves_the_rest_unnumbered(tmp_path):
    """OpenAI Live and Soniox Omnio say they are not realtime, but their API answers again with no new context."""
    hello, booked = said("Hello."), said("Booked.")
    got, call = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        [SYS, ASK, hello],
        answer_start(),
        answer_start(),
        [SYS, ASK, hello, booked],
    )
    assert got[-1] == ("turn", "Booked.", None)  # a second answer to one request: which was which is not known
    assert any("answered without a request" in gap for gap in call.gaps)


async def test_a_broadcasts_copy_of_an_answers_start_is_one_answer(tmp_path):
    hello = said("Hello.")
    first = answer_start()
    got, _ = await frames(tmp_path, [SYS, ASK], first, answer_start(copy_of=first), [SYS, ASK, hello])
    assert got[-1] == ("turn", "Hello.", 2)


async def test_words_the_agents_code_spoke_are_not_the_models(tmp_path):
    """A filler a tool's handler speaks with TTSSpeakFrame: kept in the context as the agent's, made by no request."""
    from pipecat.frames.frames import TTSSpeakFrame

    filler, booked = said("One moment please."), said("Booked.")
    got, _ = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        TTSSpeakFrame("One moment please."),
        [SYS, ASK, filler],
        answer_start(),
        [SYS, ASK, filler, booked],
    )
    assert got[1:] == [("turn", "One moment please.", None), ("turn", "Booked.", 3)]


async def test_a_context_sent_straight_to_the_model_is_a_request(tmp_path):
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.observers.base_observer import FramePushed
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.frame_processor import FrameDirection
    from pipecat.services.llm_service import LLMService

    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.adapters.pipecat.recorder import CallRecorder

    class Somewhere:  # not the model, not an aggregator
        pass

    rec = CallRecorder(tmp_path, agent_name="clinic")
    context, hello = LLMContext(messages=[SYS, ASK]), said("Hello.")
    for destination in (LLMService(), Somewhere()):
        frame = LLMContextFrame(context=context)
        await rec.on_push_frame(FramePushed(Somewhere(), destination, frame, FrameDirection.DOWNSTREAM, 0))
        context.set_messages([SYS, ASK, hello])
    await rec.cleanup()
    events = RecordingSource().load(rec.folder).events
    assert [e.seen_at for e in events] == [1, 2]  # "Hello." written at the second, which was no request


async def test_a_code_filler_cut_short_is_still_the_codes_and_the_models_words_stay_the_models(tmp_path):
    from pipecat.frames.frames import TTSSpeakFrame

    booked, cut = said("Booked."), said("One moment")  # the filler, cut before its last word
    got, _ = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        TTSSpeakFrame("One moment please."),
        [SYS, ASK, booked],  # the model's words first, the filler still to come
        answer_start(),
        [SYS, ASK, booked, cut],
    )
    assert got[1:] == [("turn", "Booked.", 2), ("turn", "One moment", None)]


# Second re-review of Milestone 28.
def announced(*call_ids):
    """Pipecat announces an answer's tool calls together."""
    from pipecat.frames.frames import FunctionCallFromLLM, FunctionCallsStartedFrame

    return FunctionCallsStartedFrame(function_calls=[FunctionCallFromLLM("check", c, {}, None) for c in call_ids])


def called(call_id):
    return {
        "role": "assistant",
        "tool_calls": [{"id": call_id, "type": "function", "function": {"name": "check", "arguments": "{}"}}],
    }


def answered(call_id):
    return {"role": "tool", "tool_call_id": call_id, "content": "done"}


async def test_two_answers_written_at_one_request_stop_the_numbering(tmp_path):
    """OpenAI Live answers the check's result by booking at once, before the next context: two announcements."""
    c1, r1, c2, r2 = called("c1"), answered("c1"), called("c2"), answered("c2")
    got, call = await frames(
        tmp_path, [SYS, ASK], answer_start(), announced("c1"), announced("c2"), [SYS, ASK, c1, r1, c2, r2]
    )
    assert [g[2] for g in got if g[0] == "tool_call"] == [None, None]
    assert any("answered without a request" in gap for gap in call.gaps)


async def test_parallel_calls_of_one_answer_are_numbered(tmp_path):
    c1, r1, c2, r2 = called("c1"), answered("c1"), called("c2"), answered("c2")
    got, _ = await frames(tmp_path, [SYS, ASK], answer_start(), announced("c1", "c2"), [SYS, ASK, c1, r1, c2, r2])
    assert [g[2] for g in got if g[0] == "tool_call"] == [2, 2]


async def test_a_filler_never_put_in_the_context_takes_nothing(tmp_path):
    from pipecat.frames.frames import TTSSpeakFrame

    hold = said("Please hold.")
    got, _ = await frames(
        tmp_path, [SYS, ASK], answer_start(), TTSSpeakFrame("Please hold.", append_to_context=False), [SYS, ASK, hold]
    )
    assert got[-1] == ("turn", "Please hold.", 2)  # the model's own words, though the code had said the same


async def test_a_filler_takes_one_message_and_is_gone_at_the_callers_next_line(tmp_path):
    from pipecat.frames.frames import TTSSpeakFrame

    filler, ask2, later = said("One moment."), {"role": "user", "content": "And Monday?"}, said("One moment.")
    got, _ = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        TTSSpeakFrame("One moment."),
        TTSSpeakFrame("One moment."),
        [SYS, ASK, filler],  # one filler said, the other not kept (cut before a word)
        [SYS, ASK, filler, ask2],
        answer_start(),
        [SYS, ASK, filler, ask2, later],  # the model's own words after the caller's next line
    )
    assert got[1] == ("turn", "One moment.", None) and got[-1] == ("turn", "One moment.", 4)


async def test_a_filler_takes_only_the_message_that_said_it(tmp_path):
    """The model may say the filler's words itself, later in the same reply: that message is the model's."""
    from pipecat.frames.frames import TTSSpeakFrame

    filler, c1, r1, again = said("One moment."), called("c1"), answered("c1"), said("One moment.")
    got, _ = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        TTSSpeakFrame("One moment."),
        announced("c1"),
        [SYS, ASK, filler, c1, r1],
        answer_start(),
        [SYS, ASK, filler, c1, r1, again],
    )
    assert got[1] == ("turn", "One moment.", None) and got[-1] == ("turn", "One moment.", 3)


# Third check of Milestone 28: which request each announcement answered.
async def test_a_second_answer_after_a_write_between_stops_the_numbering(tmp_path):
    """OpenAI Live: the turn's end writes the first call and its result; the model then calls again, unasked."""
    c1, r1, c2, r2 = called("c1"), answered("c1"), called("c2"), answered("c2")
    got, call = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        announced("c1"),
        Passed([SYS, ASK, c1, r1]),
        announced("c2"),
        Passed([SYS, ASK, c1, r1, c2, r2]),
    )
    assert [g[2] for g in got if g[0] == "tool_call"] == [2, None]
    assert any("answered without a request" in gap for gap in call.gaps)


async def test_a_call_written_after_a_later_request_stops_the_numbering(tmp_path):
    """Its number would say it answered the later request."""
    ask2, c1, r1 = {"role": "user", "content": "And Monday?"}, called("c1"), answered("c1")
    got, call = await frames(
        tmp_path, [SYS, ASK], answer_start(), announced("c1"), [SYS, ASK, ask2], [SYS, ASK, ask2, c1, r1]
    )
    assert [g[2] for g in got if g[0] == "tool_call"] == [None]
    assert any("which answer each step was" in gap for gap in call.gaps)


async def test_a_broadcasts_copy_of_an_announcement_is_one_answer(tmp_path):
    c1, r1 = called("c1"), answered("c1")
    first = announced("c1")
    copy = announced("c1")
    copy.broadcast_sibling_id = first.id
    got, call = await frames(tmp_path, [SYS, ASK], answer_start(), first, copy, [SYS, ASK, c1, r1])
    assert [g[2] for g in got if g[0] == "tool_call"] == [2]
    assert not any("answer" in gap for gap in call.gaps)


async def test_a_filler_written_with_the_callers_next_line_is_still_the_codes(tmp_path):
    from pipecat.frames.frames import TTSSpeakFrame

    filler, ask2 = said("One moment."), {"role": "user", "content": "And Monday?"}
    got, _ = await frames(tmp_path, [SYS, ASK], answer_start(), TTSSpeakFrame("One moment."), [SYS, ASK, filler, ask2])
    assert got[1] == ("turn", "One moment.", None)


async def test_an_announcement_seen_twice_is_one_answer(tmp_path):
    c1, r1 = called("c1"), answered("c1")
    first = announced("c1")
    got, call = await frames(tmp_path, [SYS, ASK], answer_start(), first, first, [SYS, ASK, c1, r1])
    assert [g[2] for g in got if g[0] == "tool_call"] == [2]
    assert not any("answer" in gap for gap in call.gaps)


async def test_a_call_announced_with_no_answer_begun_stops_the_numbering(tmp_path):
    """OpenAI Live: a fast tool's result goes back before the model announces its next parallel call on its own."""
    c1, r1, c2, r2 = called("c1"), answered("c1"), called("c2"), answered("c2")
    got, call = await frames(
        tmp_path,
        [SYS, ASK],
        answer_start(),
        announced("c1"),
        [SYS, ASK, c1, r1],
        announced("c2"),
        [SYS, ASK, c1, r1, c2, r2],
    )
    assert [g[2] for g in got if g[0] == "tool_call"] == [2, None]
    assert any("answered without a request" in gap for gap in call.gaps)
