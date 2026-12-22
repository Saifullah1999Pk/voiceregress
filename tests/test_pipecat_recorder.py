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
    assert any("context" in g for g in call.gaps)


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
