"""The Pipecat recorder writes a folder the shared reader imports, and never disturbs the call."""

import asyncio
import json

import pytest

pytest.importorskip("pipecat")
from pipecat.frames.frames import EndFrame, InputAudioRawFrame, LLMContextFrame
from pipecat.observers.base_observer import FramePushed
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection

from voiceregress.adapters.folder import RecordingSource
from voiceregress.adapters.pipecat.recorder import CallRecorder

SYSTEM = {"role": "system", "content": "You book appointments for a dental clinic."}
USER = {"role": "user", "content": "A cleaning on Friday at 3, please."}
CALLS = {
    "role": "assistant",
    "content": "Let me check.",
    "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "check_availability", "arguments": '{"day": "Friday"}'}},
        {"id": "c2", "type": "function", "function": {"name": "note", "arguments": "{}"}},
    ],
}
RESULTS = [
    {"role": "tool", "tool_call_id": "c1", "content": '{"free": ["15:00"]}'},
    {"role": "tool", "tool_call_id": "c2", "content": '{"ok": false}'},
]
REPLY = {"role": "assistant", "content": "Friday at 3 is free."}


def pushed(frame):
    return FramePushed(source=None, destination=None, frame=frame, direction=FrameDirection.DOWNSTREAM, timestamp=0)


async def show(recorder, *messages):
    await recorder.on_push_frame(pushed(LLMContextFrame(context=LLMContext(messages=list(messages)))))


def recorder(tmp_path, **options):
    return CallRecorder(tmp_path, agent_name="clinic", agent_inputs={"clinic": "north"}, agent_version="v1", **options)


async def test_a_pipecat_call_is_imported_whole(tmp_path):
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER)
    await show(rec, SYSTEM, USER, CALLS, *RESULTS, REPLY)  # the context grows: only what is new is written
    await rec.on_push_frame(pushed(EndFrame()))
    await rec.cleanup()
    call = RecordingSource().load(rec.folder)
    assert [e.type for e in call.events] == [
        "turn",
        "turn",
        "tool_call",
        "tool_call",
        "tool_result",
        "tool_result",
        "turn",
    ]
    assert call.source.framework == "pipecat" and call.agent_inputs == {"clinic": "north"}
    assert [e.ok for e in call.events if e.type == "tool_result"] == [True, False]
    assert call.gaps == []


async def test_what_was_said_is_on_disk_before_the_call_ends(tmp_path):
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER)
    call = RecordingSource().load(rec.folder)
    assert [e.type for e in call.events] == ["turn"]
    assert any("did not finish" in g for g in call.gaps)


async def test_a_trimmed_context_writes_nothing_twice(tmp_path):
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER, CALLS, *RESULTS)
    await show(rec, SYSTEM, *RESULTS, REPLY)  # the agent dropped old messages to keep the context short
    await rec.finish()
    call = RecordingSource().load(rec.folder)
    assert [e.type for e in call.events].count("tool_result") == 2
    assert call.events[-1].text == "Friday at 3 is free."
    assert call.gaps == []  # what was dropped from the context had been written already


async def test_the_callers_audio_is_kept(tmp_path):
    rec = recorder(tmp_path)
    for _ in range(3):
        frame = InputAudioRawFrame(audio=b"\x01\x00" * 160, sample_rate=16000, num_channels=1)
        await rec.on_push_frame(pushed(frame))
    meta = json.loads((rec.folder / "recording.json").read_text(encoding="utf-8"))
    assert meta["audio_started_at"] is not None  # written at once: a call that stops mid-way keeps its audio
    await show(rec, SYSTEM, USER)
    await rec.finish()
    [ref] = RecordingSource().load(rec.folder).audio
    assert (ref.channel, ref.sample_rate) == ("caller", 16000)


async def test_a_recorder_error_is_written_down_and_never_raised(tmp_path):
    rec = recorder(tmp_path)

    class Broken:
        def get_messages(self):
            raise RuntimeError("context gone")

    frame = LLMContextFrame(context=LLMContext(messages=[USER]))
    frame.context = Broken()
    await rec.on_push_frame(pushed(frame))  # no exception here
    await rec.finish()
    assert any("context gone" in g for g in RecordingSource().load(rec.folder).gaps)


def test_a_folder_that_cannot_be_made_does_not_stop_the_call(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("x", encoding="utf-8")
    rec = CallRecorder(blocked, agent_name="clinic")
    assert rec.folder is None
    asyncio.run(rec.on_push_frame(pushed(EndFrame())))


async def test_it_records_a_real_pipeline(tmp_path):
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineTask
    from pipecat.processors.filters.identity_filter import IdentityFilter

    rec = recorder(tmp_path)
    task = PipelineTask(Pipeline([IdentityFilter(), IdentityFilter()]), observers=[rec])
    await task.queue_frames([LLMContextFrame(context=LLMContext(messages=[SYSTEM, USER, REPLY])), EndFrame()])
    await asyncio.wait_for(PipelineRunner(handle_sigint=False).run(task), 10)
    call = RecordingSource().load(rec.folder)
    assert [e.type for e in call.events] == ["turn", "turn"] and call.gaps == []


async def frame(rec, context):
    await rec.on_push_frame(pushed(LLMContextFrame(context=context)))


async def test_the_last_reply_after_the_end_of_the_call_is_kept(tmp_path):
    """The EndFrame is first pushed at the start of the pipeline while the last reply still drains behind it."""
    rec = recorder(tmp_path)
    context = LLMContext(messages=[dict(SYSTEM), dict(USER)])
    await frame(rec, context)
    await rec.on_push_frame(pushed(EndFrame()))
    context.add_message({"role": "assistant", "content": "Goodbye, see you Friday."})  # the aggregator, later
    await rec.cleanup()  # Pipecat calls it once the pipeline has stopped
    call = RecordingSource().load(rec.folder)
    assert call.events[-1].text == "Goodbye, see you Friday." and call.gaps == []


async def test_a_tool_result_filled_in_later_is_written_once_with_its_result(tmp_path):
    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    result = {"role": "tool", "tool_call_id": "c1", "content": "IN_PROGRESS"}
    context = LLMContext(messages=[dict(SYSTEM), dict(USER), call, result])
    await frame(rec, context)
    result["content"] = '{"free": ["15:00"]}'  # Pipecat settles the placeholder in place
    context.add_message({"role": "assistant", "content": "15:00 is free."})
    await frame(rec, context)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    results = [e for e in loaded.events if e.type == "tool_result"]
    assert [r.content for r in results] == ['{"free": ["15:00"]}'] and loaded.gaps == []
    assert [e.type for e in loaded.events] == ["turn", "tool_call", "tool_result", "turn"]


async def test_a_repeated_yes_after_a_trim_is_kept(tmp_path):
    rec = recorder(tmp_path)
    first_yes = {"role": "user", "content": "yes"}
    context = LLMContext(messages=[dict(SYSTEM), first_yes, {"role": "assistant", "content": "Friday?"}])
    await frame(rec, context)
    kept = context.get_messages()[1:]
    context.set_messages([context.get_messages()[0], kept[1], {"role": "user", "content": "yes"}])  # trimmed
    await frame(rec, context)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [e.text for e in loaded.events] == ["yes", "Friday?", "yes"]


async def test_a_summary_of_the_conversation_is_not_a_caller_line(tmp_path):
    rec = recorder(tmp_path)
    reply = {"role": "assistant", "content": "Friday at 16:00 is booked."}
    context = LLMContext(messages=[dict(SYSTEM), dict(USER), reply])
    await frame(rec, context)
    summary = {"role": "user", "content": "Summary: the caller wants Friday at 15:00."}
    context.set_messages([context.get_messages()[0], summary, reply])  # Pipecat's summariser
    await frame(rec, context)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert "Summary" not in " ".join(e.text for e in loaded.events if e.type == "turn")
    assert any("summar" in g for g in loaded.gaps)


async def test_model_specific_messages_are_left_out_quietly(tmp_path):
    from pipecat.processors.aggregators.llm_context import LLMSpecificMessage

    rec = recorder(tmp_path)
    special = LLMSpecificMessage(llm="google", message={"thought_signature": "abc"})
    await show(rec, SYSTEM, USER, special, REPLY)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [e.type for e in loaded.events] == ["turn", "turn"] and loaded.gaps == []


async def test_a_pipecat_call_says_its_steps_within_a_reply_may_be_out_of_order(tmp_path):
    """Pipecat keeps each parallel call as its own message and a reply's words after its calls (review of M6)."""
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER, CALLS, *RESULTS, REPLY)
    await rec.on_push_frame(pushed(EndFrame()))
    await rec.cleanup()
    assert RecordingSource().load(rec.folder).steps_in_order is False


async def test_a_message_the_clinics_code_added_is_a_note(tmp_path):
    rec = recorder(tmp_path)
    nudge = {"role": "system", "content": "The caller has gone quiet."}
    await show(rec, SYSTEM, USER, REPLY, nudge)
    await rec.on_push_frame(pushed(EndFrame()))
    await rec.cleanup()
    events = RecordingSource().load(rec.folder).events
    assert [e.type for e in events] == ["turn", "turn", "note"]  # the instructions before the first line stay out
    assert (events[2].role, events[2].text) == ("system", "The caller has gone quiet.")


def _signed(signature, bookmark):
    from pipecat.processors.aggregators.llm_context import LLMSpecificMessage

    return LLMSpecificMessage(
        llm="google", message={"type": "thought_signature", "signature": signature, "bookmark": bookmark}
    )


async def test_geminis_thought_signatures_are_kept_with_their_steps(tmp_path):
    """Without them a replay puts Gemini 3 in another state: 10 of 10 failures came back with, 0 of 10 without."""
    rec = recorder(tmp_path)
    await show(
        rec,
        SYSTEM,
        USER,
        _signed(b"\x01call", {"function_call": "c1"}),
        CALLS,
        *RESULTS,
        _signed(b"\x02text", {"text": "Friday at 3 is free."}),
        REPLY,
    )
    await rec.on_push_frame(pushed(EndFrame()))
    await rec.cleanup()
    events = RecordingSource().load(rec.folder).events
    signed = {
        (e.type, getattr(e, "id", None) or getattr(e, "text", None)): e.signature
        for e in events
        if getattr(e, "signature", None)
    }
    assert signed == {("tool_call", "c1"): "AWNhbGw=", ("turn", "Friday at 3 is free."): "AnRleHQ="}


async def test_a_text_signature_goes_to_its_own_reply_not_an_earlier_one(tmp_path):
    rec = recorder(tmp_path)
    first = {"role": "assistant", "content": "Okay."}
    later = {"role": "assistant", "content": "Okay. Which time would you like?"}
    await show(
        rec,
        SYSTEM,
        USER,
        first,
        {"role": "user", "content": "Friday."},
        _signed(b"\x02text", {"text": "Okay. Which time would you like?"}),
        later,
    )
    await rec.on_push_frame(pushed(EndFrame()))
    await rec.cleanup()
    lines = [
        (e.text, e.signature)
        for e in RecordingSource().load(rec.folder).events
        if e.type == "turn" and e.speaker == "agent"
    ]
    assert lines == [("Okay.", None), ("Okay. Which time would you like?", "AnRleHQ=")]
