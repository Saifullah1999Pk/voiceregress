"""The Pipecat recorder writes a folder the shared reader imports, and never disturbs the call."""

import asyncio
import copy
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


CONTEXTS = {}  # one context per recorder, as in a call: Pipecat changes its messages, never the object


async def show(recorder, *messages):
    context = CONTEXTS.get(recorder.folder)
    if context is None:
        context = CONTEXTS[recorder.folder] = LLMContext(messages=list(messages))
    else:
        context.set_messages(list(messages))
    await recorder.on_push_frame(pushed(LLMContextFrame(context=context)))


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


async def test_a_tool_whose_handler_raised_is_recorded_as_failed(tmp_path):
    """Pipecat puts a stand-in text in the context; only its result frame says the handler raised."""
    from pipecat.frames.frames import FunctionCallResultFrame

    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    stand_in = {
        "role": "tool",
        "tool_call_id": "c1",
        "content": '"The function `check_availability` failed and returned no result."',
    }
    await show(rec, SYSTEM, USER, call)
    await rec.on_push_frame(
        pushed(FunctionCallResultFrame("check_availability", "c1", {}, stand_in["content"], error="KeyError: 'day'"))
    )
    await show(rec, SYSTEM, USER, call, stand_in)
    ok_call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][1]]}
    fine = {"role": "tool", "tool_call_id": "c2", "content": "noted"}
    await rec.on_push_frame(pushed(FunctionCallResultFrame("note", "c2", {}, "noted")))  # no error: it worked
    await show(rec, SYSTEM, USER, call, stand_in, ok_call, fine)
    await rec.finish()
    results = [e for e in RecordingSource().load(rec.folder).events if e.type == "tool_result"]
    assert [r.ok for r in results] == [False, True]


@pytest.mark.parametrize(
    "content", ["CANCELLED", "CANCELLED: this tool call was cancelled before it returned a result"]
)
async def test_a_cancelled_tool_is_recorded_as_failed(tmp_path, content):
    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    await show(rec, SYSTEM, USER, call, {"role": "tool", "tool_call_id": "c1", "content": content})
    await rec.finish()
    [result] = [e for e in RecordingSource().load(rec.folder).events if e.type == "tool_result"]
    assert result.ok is False


async def test_a_result_that_never_arrived_is_kept_as_failed_and_said(tmp_path):
    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    await show(rec, SYSTEM, USER, call, {"role": "tool", "tool_call_id": "c1", "content": "IN_PROGRESS"})
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    [result] = [e for e in loaded.events if e.type == "tool_result"]
    assert (result.content, result.ok) == ("IN_PROGRESS", False)
    assert any("c1 never arrived" in g for g in loaded.gaps)


async def test_the_same_message_object_added_twice_loses_nothing(tmp_path):
    """An agent that sends one constant nudge each time the caller goes quiet appends the same dict again."""
    nudge = {"role": "developer", "content": "The caller is quiet: ask again."}
    first, again = {"role": "user", "content": "Hello?"}, {"role": "user", "content": "Friday."}
    reply = {"role": "assistant", "content": "Which day?"}
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, first, nudge)
    await show(rec, SYSTEM, first, nudge, reply, again, nudge)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [(e.type, e.text) for e in loaded.events] == [
        ("turn", "Hello?"),
        ("note", "The caller is quiet: ask again."),
        ("turn", "Which day?"),
        ("turn", "Friday."),
        ("note", "The caller is quiet: ask again."),
    ]
    assert loaded.gaps == []


async def test_a_guess_at_the_callers_line_is_not_recorded(tmp_path):
    """Pipecat's eager turn ending sends a speculative context with a guessed line before the turn is over."""
    rec = recorder(tmp_path)
    await show(rec, SYSTEM)
    guess = LLMContext(messages=[SYSTEM, {"role": "user", "content": "Friday at"}])
    await rec.on_push_frame(pushed(LLMContextFrame(context=guess, speculation=True)))
    await show(rec, SYSTEM, {"role": "user", "content": "Friday at three."})
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [e.text for e in loaded.events] == ["Friday at three."] and loaded.gaps == []


async def test_a_context_rebuilt_from_copies_is_not_written_twice(tmp_path):
    reply = {"role": "assistant", "content": "Which day?"}
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER, reply)
    copies = [json.loads(json.dumps(m)) for m in (SYSTEM, USER, reply)]  # a reset, or a context read back from JSON
    await show(rec, *copies, {"role": "user", "content": "Friday."})
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [e.text for e in loaded.events] == [USER["content"], "Which day?", "Friday."]
    assert any("rebuilt" in g for g in loaded.gaps)


async def test_a_change_of_tools_during_the_call_is_said(tmp_path):
    from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
    from pipecat.adapters.schemas.function_schema import FunctionSchema

    def tools(*names):
        return ToolsSchema(
            standard_tools=[FunctionSchema(name=n, description=n, properties={}, required=[]) for n in names]
        )

    rec = recorder(tmp_path)
    context = LLMContext(messages=[SYSTEM, USER], tools=tools("check", "book"))
    await frame(rec, context)
    context.add_message(REPLY)
    await frame(rec, context)
    assert RecordingSource().load(rec.folder).gaps[-1].startswith("the recorder did not finish")  # no change yet
    context.set_tools(tools("check"))  # LLMSetToolsFrame, or the agent's code
    context.add_message({"role": "user", "content": "Then cancel."})
    await frame(rec, context)
    await rec.finish()
    assert any("instructions or tools changed" in g for g in RecordingSource().load(rec.folder).gaps)


class Clock:
    """A clock that moves on at each reading: the order of items does not hang on a coarse system clock."""

    def __init__(self):
        self.now = 1797933500.0

    def time(self):
        self.now += 1
        return self.now


@pytest.fixture
def clock(monkeypatch):
    import voiceregress.adapters.pipecat.recorder as module

    ticking = Clock()
    monkeypatch.setattr(module, "time", ticking)
    return ticking


async def test_a_background_tools_result_is_written_once_where_it_started(tmp_path, clock):
    from pipecat.processors.aggregators.async_tool_messages import (
        build_final_result_message,
        build_intermediate_result_message,
        build_started_message,
    )

    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    started = build_started_message("c1")
    waiting = {"role": "assistant", "content": "I am checking, one moment."}
    await show(rec, SYSTEM, USER, call, started)
    progress = build_intermediate_result_message("c1", "half done")
    await show(rec, SYSTEM, USER, call, started, waiting, progress)
    unknown = build_final_result_message("c9", "not ours")
    final = build_final_result_message("c1", '{"free": ["15:00"]}')
    await show(rec, SYSTEM, USER, call, started, waiting, progress, unknown, final)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [(e.type, getattr(e, "content", None)) for e in loaded.events if e.type != "turn"] == [
        ("tool_call", None),
        ("tool_result", '{"free": ["15:00"]}'),
    ]
    assert [e.type for e in loaded.events] == ["turn", "tool_call", "tool_result", "turn"]  # where it started
    assert loaded.gaps == []


@pytest.mark.parametrize("content", ['{"type": "other", "async_tool": 1}', "the async_tool word in plain text"])
async def test_a_tools_result_that_only_mentions_async_tool_is_an_ordinary_result(tmp_path, content):
    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    await show(rec, SYSTEM, USER, call, {"role": "tool", "tool_call_id": "c1", "content": content})
    await rec.finish()
    assert [e.content for e in RecordingSource().load(rec.folder).events if e.type == "tool_result"] == [content]


async def test_a_result_filled_in_later_keeps_the_place_it_first_had(tmp_path, clock):
    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    result = {"role": "tool", "tool_call_id": "c1", "content": "IN_PROGRESS"}
    context = LLMContext(messages=[dict(SYSTEM), dict(USER), call, result])
    await frame(rec, context)
    context.add_message({"role": "assistant", "content": "One moment."})
    await frame(rec, context)  # still the placeholder: nothing written for it yet
    assert "IN_PROGRESS" not in (rec.folder / "events.jsonl").read_text(encoding="utf-8")
    result["content"] = '{"free": ["15:00"]}'
    await frame(rec, context)
    await rec.finish()
    assert [e.type for e in RecordingSource().load(rec.folder).events] == ["turn", "tool_call", "tool_result", "turn"]


async def test_only_the_text_parts_of_a_message_are_its_words(tmp_path):
    parts = [
        {"type": "text", "text": "Friday"},
        {"type": "image_url", "text": "x.png"},
        {"type": "text", "text": "3pm"},
    ]
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, {"role": "user", "content": parts})
    await rec.finish()
    assert [e.text for e in RecordingSource().load(rec.folder).events] == ["Friday 3pm"]


async def test_a_tool_call_without_arguments_has_none(tmp_path):
    call = {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "note"}}]}
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER, call)
    await rec.finish()
    [made] = [e for e in RecordingSource().load(rec.folder).events if e.type == "tool_call"]
    assert made.arguments == {}


async def test_each_audio_frame_is_written_once_however_many_processors_it_passes(tmp_path):
    import wave

    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineTask
    from pipecat.processors.filters.identity_filter import IdentityFilter

    rec = recorder(tmp_path)
    task = PipelineTask(Pipeline([IdentityFilter(), IdentityFilter(), IdentityFilter()]), observers=[rec])
    audio = [InputAudioRawFrame(audio=b"\x01\x00" * 160, sample_rate=8000, num_channels=1) for _ in range(5)]
    await task.queue_frames([*audio, LLMContextFrame(context=LLMContext(messages=[SYSTEM, USER])), EndFrame()])
    await asyncio.wait_for(PipelineRunner(handle_sigint=False).run(task), 10)
    with wave.open(str(rec.folder / "caller.wav"), "rb") as wav:
        assert (wav.getnframes(), wav.getframerate()) == (5 * 160, 8000)


async def test_audio_that_changes_its_format_is_kept_up_to_the_change(tmp_path):
    import wave

    rec = recorder(tmp_path)
    for rate in (16000, 16000, 8000):
        await rec.on_push_frame(pushed(InputAudioRawFrame(audio=b"\x01\x00" * 160, sample_rate=rate, num_channels=1)))
    await show(rec, SYSTEM, USER)
    await rec.finish()
    with wave.open(str(rec.folder / "caller.wav"), "rb") as wav:
        assert (wav.getnframes(), wav.getframerate()) == (320, 16000)
    assert any("audio changed" in g for g in RecordingSource().load(rec.folder).gaps)


async def test_nothing_is_written_after_the_end_and_a_gap_is_said_once(tmp_path):
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER, REPLY)
    for n in range(2):  # two rewrites: one gap
        await show(rec, SYSTEM, {"role": "user", "content": f"Summary {n}: a cleaning on Friday."}, USER, REPLY)
    await rec.finish()
    before = (rec.folder / "events.jsonl").read_text(encoding="utf-8")
    await show(rec, SYSTEM, USER, REPLY, {"role": "user", "content": "After the end."})
    await rec.finish()  # a second finish does nothing
    assert (rec.folder / "events.jsonl").read_text(encoding="utf-8") == before
    gaps = RecordingSource().load(rec.folder).gaps
    assert sum("summarised or rewritten" in g for g in gaps) == 1


async def test_a_line_that_only_mentions_async_tool_is_a_line(tmp_path):
    rec = recorder(tmp_path)
    line = {"role": "user", "content": '{"type": "other", "async_tool": "a word in a JSON line"}'}
    await show(rec, SYSTEM, line)
    await rec.finish()
    assert [e.text for e in RecordingSource().load(rec.folder).events] == [line["content"]]


async def test_a_rebuilt_context_keeps_a_new_line_equal_to_an_old_one(tmp_path):
    yes = {"role": "user", "content": "yes"}
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, yes)
    await show(rec, *[json.loads(json.dumps(m)) for m in (SYSTEM, yes)], REPLY, {"role": "user", "content": "yes"})
    await rec.finish()
    assert [e.text for e in RecordingSource().load(rec.folder).events] == ["yes", REPLY["content"], "yes"]


async def test_a_repeated_nudge_after_a_trim_loses_no_caller_line(tmp_path):
    """The same nudge object twice, the older one trimmed away, then a new line and the nudge again."""
    nudge = {"role": "developer", "content": "The caller is quiet: ask again."}
    u1, u2, u3 = ({"role": "user", "content": t} for t in ("Hello?", "Friday.", "At three."))
    rec = recorder(tmp_path)
    context = LLMContext(messages=[SYSTEM, u1, nudge, u2, nudge])
    await frame(rec, context)
    context.set_messages([SYSTEM, u2, nudge, u3, nudge])  # trimmed to the last messages, then two more
    await frame(rec, context)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [e.text for e in loaded.events if e.type == "turn"] == ["Hello?", "Friday.", "At three."]
    assert [e.type for e in loaded.events].count("note") == 3 and loaded.gaps == []


async def test_a_context_reset_with_new_messages_keeps_a_line_equal_to_an_old_one(tmp_path):
    """Pipecat Flows resets the context to new objects at a node: [role, task], then the caller's next line."""
    role = {"role": "system", "content": "You are the clinic's assistant."}
    yes = {"role": "user", "content": "yes"}
    rec = recorder(tmp_path)
    await show(rec, role, {"role": "developer", "content": "Ask for the day."}, yes)
    task = {"role": "developer", "content": "Confirm the booking."}
    await show(rec, dict(role), task, {"role": "user", "content": "yes"})
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert [(e.type, e.text) for e in loaded.events][-2:] == [("note", "Confirm the booking."), ("turn", "yes")]


async def test_a_second_models_context_is_not_a_change_of_tools(tmp_path):
    from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
    from pipecat.adapters.schemas.function_schema import FunctionSchema

    tools = ToolsSchema(standard_tools=[FunctionSchema(name="book", description="b", properties={}, required=[])])
    main = LLMContext(messages=[SYSTEM, USER], tools=tools)
    judge = LLMContext(messages=[{"role": "system", "content": "Is the turn complete?"}])  # another model, no tools
    rec = recorder(tmp_path)
    judge.add_message({"role": "user", "content": "Transcript so far: a cleaning on Friday."})
    for context in (main, judge, main):
        await frame(rec, context)
    await rec.finish()
    loaded = RecordingSource().load(rec.folder)
    assert not any("tools changed" in g for g in loaded.gaps)
    assert [e.text for e in loaded.events] == [USER["content"]]  # the other model's messages stay out
    assert any("another model's context" in g for g in loaded.gaps)


async def test_a_failed_tool_seen_late_is_known_by_pipecats_own_words(tmp_path):
    """An observer that falls behind sees the result already filled in, before the frame that says it failed."""
    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    for words in ("failed and returned no result.", "is not currently available."):
        text = json.dumps(f"The function `check_availability` {words}")
        await show(rec, SYSTEM, USER, call, {"role": "tool", "tool_call_id": "c1", "content": text})
    await rec.finish()
    results = [e for e in RecordingSource().load(rec.folder).events if e.type == "tool_result"]
    assert results and all(r.ok is False for r in results)


async def test_a_rebuilt_context_matches_each_earlier_message_once(tmp_path):
    yes = {"role": "user", "content": "yes"}
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, yes)
    await show(rec, dict(SYSTEM), dict(yes), {"role": "user", "content": "yes"})  # the old yes, then a new one
    await rec.finish()
    assert [e.text for e in RecordingSource().load(rec.folder).events] == ["yes", "yes"]


async def test_a_failed_tool_with_words_of_its_own_is_known_by_its_result_frame(tmp_path):
    """Only the result frame says the handler raised when the text in the context is not Pipecat's usual one."""
    from pipecat.frames.frames import FunctionCallResultFrame

    rec = recorder(tmp_path)
    call = {"role": "assistant", "tool_calls": [CALLS["tool_calls"][0]]}
    await show(rec, SYSTEM, USER, call)
    await rec.on_push_frame(pushed(FunctionCallResultFrame("check_availability", "c1", {}, "Sorry.", error="Timeout")))
    await show(rec, SYSTEM, USER, call, {"role": "tool", "tool_call_id": "c1", "content": '"Sorry."'})
    await rec.finish()
    [result] = [e for e in RecordingSource().load(rec.folder).events if e.type == "tool_result"]
    assert result.ok is False


async def test_only_googles_signatures_with_a_bookmark_are_kept_as_given(tmp_path):
    from pipecat.processors.aggregators.llm_context import LLMSpecificMessage

    other = LLMSpecificMessage(
        llm="openai", message={"type": "thought_signature", "signature": b"x", "bookmark": {"text": "Hi."}}
    )
    unmarked = LLMSpecificMessage(llm="google", message={"type": "thought_signature", "signature": b"y"})
    as_text = LLMSpecificMessage(
        llm="google", message={"type": "thought_signature", "signature": "AnRleHQ=", "bookmark": {"text": "Hi."}}
    )
    rec = recorder(tmp_path)
    await show(rec, SYSTEM, USER, other, unmarked, as_text, {"role": "assistant", "content": "Hi."})
    await rec.finish()
    signed = [
        line
        for line in (rec.folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if "thought_signature" in line
    ]
    assert len(signed) == 1 and '"AnRleHQ="' in signed[0]


# Milestone 27: when each turn was spoken, from Pipecat's speaking frames.
class FixedClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


async def at(rec, clock, when, frame):
    clock.now = 1000.0 + when
    await rec.on_push_frame(pushed(frame))


async def show_at(rec, clock, when, *messages):
    clock.now = 1000.0 + when
    await show(rec, *messages)


def speaking():
    from pipecat.frames.frames import (
        BotStartedSpeakingFrame,
        BotStoppedSpeakingFrame,
        InterruptionFrame,
        UserStartedSpeakingFrame,
        UserStoppedSpeakingFrame,
    )

    return (
        UserStartedSpeakingFrame,
        UserStoppedSpeakingFrame,
        BotStartedSpeakingFrame,
        BotStoppedSpeakingFrame,
        InterruptionFrame,
    )


USER2 = {"role": "user", "content": "And on Monday?"}


async def a_timed_call(tmp_path, cut=False, still_speaking=False):
    from voiceregress.adapters.pipecat import recorder as module

    user_on, user_off, bot_on, bot_off, interruption = speaking()
    clock = FixedClock()
    rec = module.CallRecorder(tmp_path, agent_name="clinic", _clock=clock)
    await at(rec, clock, 10.0, user_on())
    await at(rec, clock, 12.0, user_off())
    await show_at(rec, clock, 12.5, SYSTEM, USER)
    await at(rec, clock, 13.0, bot_on())
    if cut:
        await at(rec, clock, 13.9, user_on())
        await at(rec, clock, 14.0, interruption())
        await at(rec, clock, 14.1, bot_off())
        await at(rec, clock, 15.0, user_off())
    else:
        if not still_speaking:
            await at(rec, clock, 15.0, bot_off())
        await at(rec, clock, 16.0, user_on())
        await at(rec, clock, 17.0, user_off())
    await show_at(rec, clock, 17.5, SYSTEM, USER, REPLY, USER2)
    await rec.cleanup()
    return RecordingSource().load(rec.folder)


def turns(call):
    return [(e.speaker, e.spoke_from_ms, e.spoke_to_ms, e.interrupted) for e in call.events if e.type == "turn"]


async def test_turns_carry_when_they_were_spoken(tmp_path):
    from voiceregress.evaluation.timing import Reply, replies

    call = await a_timed_call(tmp_path)
    assert turns(call) == [("caller", 0, 2000, None), ("agent", 3000, 5000, None), ("caller", 6000, 7000, None)]
    assert replies(call) == [Reply(event_seq=2, after_ms=1000)]


async def test_an_agent_the_caller_cut_off_is_marked(tmp_path):
    from voiceregress.evaluation.timing import CutOff, cut_offs

    call = await a_timed_call(tmp_path, cut=True)
    assert turns(call)[1] == ("agent", 3000, 4100, True)
    assert turns(call)[2][3] is None  # the caller's turn is never the one cut off
    assert cut_offs(call) == [CutOff(event_seq=2, into_ms=900)]


async def test_an_agent_still_speaking_when_its_message_is_written_has_only_its_start(tmp_path):
    call = await a_timed_call(tmp_path, still_speaking=True)
    assert turns(call)[1] == ("agent", 3000, None, None)


async def test_two_replies_in_one_batch_are_left_without_times(tmp_path):
    from voiceregress.adapters.pipecat import recorder as module

    _, _, bot_on, bot_off, _ = speaking()
    clock = FixedClock()
    rec = module.CallRecorder(tmp_path, agent_name="clinic", _clock=clock)
    await at(rec, clock, 1.0, bot_on())
    await at(rec, clock, 2.0, bot_off())
    await at(rec, clock, 3.0, bot_on())
    await at(rec, clock, 4.0, bot_off())
    await show_at(
        rec, clock, 5.0, SYSTEM, {"role": "assistant", "content": "Hello."}, {"role": "assistant", "content": "Anyone?"}
    )
    await rec.cleanup()
    assert [t[1:3] for t in turns(RecordingSource().load(rec.folder))] == [(None, None), (None, None)]


async def test_an_interruption_while_the_agent_is_silent_marks_nothing(tmp_path):
    from voiceregress.adapters.pipecat import recorder as module

    _, _, bot_on, bot_off, interruption = speaking()
    clock = FixedClock()
    rec = module.CallRecorder(tmp_path, agent_name="clinic", _clock=clock)
    await at(rec, clock, 1.0, bot_on())
    await at(rec, clock, 2.0, bot_off())
    await at(rec, clock, 3.0, interruption())
    await show_at(rec, clock, 4.0, SYSTEM, REPLY)
    await rec.cleanup()
    assert turns(RecordingSource().load(rec.folder)) == [("agent", 0, 1000, None)]


async def aggregator_call(tmp_path, barge=False, noise=False, speech=0.4):
    """A Pipecat 1.19 pipeline as an agent builds one, its services faked: the real user aggregator (voice detection
    starts a turn, a speech timeout ends it), a model, a real TTS service and a real output transport, which pushes the
    bot's speaking frames upstream, and the real assistant aggregator. Two caller lines; with ``barge`` the second
    cuts into the first reply; with ``noise`` a cough comes first."""
    import math
    import struct

    from pipecat.frames.frames import (
        LLMFullResponseEndFrame,
        LLMFullResponseStartFrame,
        LLMTextFrame,
        OutputAudioRawFrame,
        TranscriptionFrame,
        TTSAudioRawFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_response_universal import (
        LLMContextAggregatorPair,
        LLMUserAggregatorParams,
    )
    from pipecat.processors.frame_processor import FrameProcessor
    from pipecat.services.tts_service import TTSService
    from pipecat.transports.base_output import BaseOutputTransport
    from pipecat.transports.base_transport import TransportParams
    from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
    from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
    from pipecat.turns.user_turn_strategies import UserTurnStrategies

    rate = 16000

    class Model(FrameProcessor):
        replies = 0

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, LLMContextFrame) and direction == FrameDirection.DOWNSTREAM:
                if not frame.speculation and frame.context.get_messages()[-1].get("role") == "user":
                    await asyncio.sleep(0.1)
                    Model.replies += 1
                    await self.push_frame(LLMFullResponseStartFrame())
                    await self.push_frame(LLMTextFrame(f"Reply {Model.replies} first. "))
                    await self.push_frame(LLMTextFrame(f"Reply {Model.replies} second."))
                    await self.push_frame(LLMFullResponseEndFrame())
                return
            await self.push_frame(frame, direction)

    class Voice(TTSService):
        def __init__(self, **kw):
            super().__init__(push_start_frame=True, push_stop_frames=True, sample_rate=rate, **kw)

        def can_generate_metrics(self):
            return False

        async def run_tts(self, text, context_id):
            audio = b"".join(struct.pack("<h", int(8000 * math.sin(i / 8))) for i in range(int(rate * speech)))
            for i in range(0, len(audio), rate // 50 * 2):
                yield TTSAudioRawFrame(audio[i : i + rate // 50 * 2], rate, 1, context_id=context_id)

    class Output(BaseOutputTransport):
        async def start(self, frame):
            await super().start(frame)
            await self.set_transport_ready(frame)

        async def write_frame(self, frame):
            if isinstance(frame, OutputAudioRawFrame):
                await asyncio.sleep(len(frame.audio) / 2 / rate)  # in real time, as a socket paces it
            return True

    rec = recorder(tmp_path)
    context = LLMContext(messages=[SYSTEM])
    pair = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=UserTurnStrategies(
                start=[VADUserTurnStartStrategy()], stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.2)]
            )
        ),
    )
    output = Output(TransportParams(audio_out_enabled=True, audio_out_sample_rate=rate))
    task = PipelineTask(
        Pipeline([pair.user(), Model(), Voice(), output, pair.assistant()]), params=PipelineParams(), observers=[rec]
    )

    async def caller():
        await asyncio.sleep(0.5)
        if noise:  # voice detection hears it; no words
            await task.queue_frames([VADUserStartedSpeakingFrame()])
            await asyncio.sleep(0.3)
            await task.queue_frames([VADUserStoppedSpeakingFrame()])
            await asyncio.sleep(6.5)  # past Pipecat's timeout for a turn with no words: its own turn, ended
        for n, words in enumerate(["A cleaning on Friday.", "Yes please."]):
            await task.queue_frames([VADUserStartedSpeakingFrame()])
            await asyncio.sleep(0.8)
            await task.queue_frames([TranscriptionFrame(words, "u", "now"), VADUserStoppedSpeakingFrame()])
            await asyncio.sleep(0.4 + speech / 2 if barge and n == 0 else 1.5 + 2 * speech)
        await asyncio.sleep(0.5)
        await task.queue_frames([EndFrame()])

    await asyncio.wait_for(asyncio.gather(PipelineRunner(handle_sigint=False).run(task), caller()), 40)
    return RecordingSource().load(rec.folder)


def said(call):
    return [
        (e.speaker, e.text.split()[0], e.spoke_from_ms, e.spoke_to_ms, e.interrupted)
        for e in call.events
        if e.type == "turn"
    ]


async def test_a_real_pipecat_call_gives_both_speakers_times_and_its_replies(tmp_path):
    from voiceregress.evaluation.timing import replies

    call = await aggregator_call(tmp_path)
    turns_ = said(call)
    assert [t[0] for t in turns_] == ["caller", "agent", "caller", "agent"]
    assert all(t[2] is not None and t[3] is not None for t in turns_), turns_
    measured = replies(call)
    assert len(measured) == 2 and all(200 <= r.after_ms <= 800 for r in measured), measured


async def test_a_reply_cut_before_its_words_were_kept_leaves_the_next_reply_its_own_times(tmp_path):
    call = await aggregator_call(tmp_path, barge=True)
    turns_ = said(call)
    caller2 = next(t for t in turns_ if t[1] == "Yes")
    reply2 = next(t for t in turns_ if t[1] == "Reply" and turns_.index(t) > turns_.index(caller2))
    assert reply2[2] > caller2[3] and reply2[4] is None, turns_  # after the caller's line, and never cut off


async def test_a_cough_before_the_first_line_is_not_its_start(tmp_path):
    call = await aggregator_call(tmp_path, noise=True)
    first = next(e for e in call.events if e.type == "turn" and e.speaker == "caller")
    assert first.offset_ms - first.spoke_from_ms < 2000  # the line's own speech (0.8 s), not the cough 7 s before


async def test_a_caller_turn_in_two_stretches_keeps_its_first_start_and_a_stray_stop_changes_nothing(tmp_path):
    """Changed test (reason): the review found that in Pipecat a turn's stop then a start is a new turn; one turn of
    two stretches of speech is two voice-detection stretches inside it."""
    from pipecat.frames.frames import VADUserStartedSpeakingFrame as Heard
    from pipecat.frames.frames import VADUserStoppedSpeakingFrame as Quiet

    from voiceregress.adapters.pipecat import recorder as module

    user_on, user_off, _, _, _ = speaking()
    clock = FixedClock()
    rec = module.CallRecorder(tmp_path, agent_name="clinic", _clock=clock)
    await at(rec, clock, 10.2, Heard(start_secs=0.2, timestamp=1010.2))
    await at(rec, clock, 10.3, user_on())
    await at(rec, clock, 11.8, Quiet(stop_secs=0.8, timestamp=1011.8))  # spoke until 11.0
    await at(rec, clock, 11.7, Heard(start_secs=0.2, timestamp=1011.7))  # again from 11.5
    await at(rec, clock, 12.8, Quiet(stop_secs=0.8, timestamp=1012.8))  # until 12.0
    await at(rec, clock, 12.9, Quiet(stop_secs=0.8, timestamp=1012.9))  # a copy of the stop
    await show_at(rec, clock, 13.0, SYSTEM, USER)  # written before the turn's stop, as Pipecat does
    await at(rec, clock, 13.0, user_off())
    await rec.cleanup()
    assert turns(RecordingSource().load(rec.folder)) == [("caller", 0, 2000, None)]


async def test_the_callers_speech_waits_for_its_message_past_a_write_without_one(tmp_path):
    from voiceregress.adapters.pipecat import recorder as module

    user_on, user_off, bot_on, bot_off, _ = speaking()
    clock = FixedClock()
    rec = module.CallRecorder(tmp_path, agent_name="clinic", _clock=clock)
    opening = {"role": "assistant", "content": "Hello, North Clinic."}
    await at(rec, clock, 1.0, bot_on())
    await at(rec, clock, 2.0, bot_off())
    await at(rec, clock, 3.0, user_on())
    await at(rec, clock, 4.0, user_off())
    await show_at(rec, clock, 4.5, SYSTEM, opening)  # the opening alone: the caller's message comes later
    await show_at(rec, clock, 6.0, SYSTEM, opening, USER)
    await rec.cleanup()
    assert turns(RecordingSource().load(rec.folder)) == [("agent", 0, 1000, None), ("caller", 2000, 3000, None)]


# Review of Milestone 27: Pipecat 1.19's real frame order (from its source): the caller's message is written before
# its turn's stop; a broadcast frame comes twice, one each way; a reply cut before its words reached the context, and
# a caller turn of noise, leave no message.
from pipecat.frames.frames import BotStartedSpeakingFrame as BotOn  # noqa: E402
from pipecat.frames.frames import BotStoppedSpeakingFrame as BotOff  # noqa: E402
from pipecat.frames.frames import InterruptionFrame as Cut  # noqa: E402
from pipecat.frames.frames import UserStartedSpeakingFrame as UserOn  # noqa: E402
from pipecat.frames.frames import UserStoppedSpeakingFrame as UserOff  # noqa: E402

from voiceregress.evaluation.timing import replies  # noqa: E402

SYS = {"role": "system", "content": "sys"}
ORDER_U1 = {"role": "user", "content": "A cleaning on Friday."}
ORDER_A1 = {"role": "assistant", "content": "Friday is free."}
ORDER_U2 = {"role": "user", "content": "Yes please."}
ORDER_A2 = {"role": "assistant", "content": "Booked."}


class OrderClock:
    now = 1000.0

    def __call__(self):
        return self.now


class PipecatOrder:
    def __init__(self, tmp_path):
        self.clock = OrderClock()
        self.rec = CallRecorder(tmp_path, agent_name="x", _clock=self.clock)
        self.context = LLMContext(messages=[SYS])

    async def at(self, t, *frames, both=False):
        self.clock.now = 1000.0 + t
        for f in frames:
            dirs = [FrameDirection.DOWNSTREAM, FrameDirection.UPSTREAM] if both else [FrameDirection.DOWNSTREAM]
            for d in dirs:  # a broadcast: two frames, one each way (sibling ids)
                frame = f if d == dirs[0] else copy.copy(f)  # a broadcast's second frame: a copy
                await self.rec.on_push_frame(
                    FramePushed(source=None, destination=None, frame=frame, direction=d, timestamp=0)
                )

    async def ctx(self, t, *messages):
        self.clock.now = 1000.0 + t
        self.context.set_messages([SYS, *messages])
        await self.rec.on_push_frame(
            FramePushed(
                source=None,
                destination=None,
                frame=LLMContextFrame(context=self.context),
                direction=FrameDirection.DOWNSTREAM,
                timestamp=0,
            )
        )

    async def load(self):
        await self.rec.cleanup()
        return RecordingSource().load(self.rec.folder)


async def test_c1_pipecat_writes_the_callers_message_before_its_stop(tmp_path):
    """LLMUserAggregator: inference triggered (context pushed) before on_user_turn_stopped (UserStopped)."""
    c = PipecatOrder(tmp_path)
    await c.at(10, UserOn(), Cut(), both=True)
    await c.ctx(12.2, ORDER_U1)  # the user aggregator's context frame
    await c.at(12.2, UserOff(), both=True)  # then the stop
    await c.at(13, BotOn(), both=True)
    await c.at(15, BotOff(), both=True)
    await c.ctx(15, ORDER_U1, ORDER_A1)
    call = await c.load()
    assert turns(call)[0][2] is not None, "the caller's turn has no end"
    assert replies(call), "no reply measured"


async def test_c2_a_reply_cut_before_its_words_were_committed_gives_its_speech_and_cut_to_the_next(tmp_path):
    c = PipecatOrder(tmp_path)
    await c.at(10, UserOn(), Cut(), both=True)
    await c.ctx(12.2, ORDER_U1)
    await c.at(12.2, UserOff(), both=True)
    await c.at(13, BotOn(), both=True)  # reply 1, cut in its first sentence: never reaches the context
    await c.at(13.5, UserOn(), Cut(), both=True)
    await c.at(13.5, BotOff(), both=True)
    await c.ctx(15, ORDER_U1, ORDER_U2)
    await c.at(15, UserOff(), both=True)
    await c.at(16, BotOn(), both=True)
    await c.at(17, BotOff(), both=True)
    await c.ctx(17, ORDER_U1, ORDER_U2, ORDER_A2)
    call = await c.load()
    agent = turns(call)[2]
    assert agent[1] == 16000 - 10000, f"reply 2 began at 16 s, recorded {agent[1]}"
    assert agent[3] is None, "reply 2 was never cut off"


async def test_c3_an_empty_caller_turn_gives_its_start_to_the_next_caller_message(tmp_path):
    c = PipecatOrder(tmp_path)
    await c.at(0.6, UserOn(), Cut(), both=True)  # a cough: no transcript
    await c.at(5.9, UserOff(), both=True)  # the stop timeout ends the empty turn
    await c.at(7.9, UserOn(), Cut(), both=True)
    await c.ctx(9.1, ORDER_U1)
    await c.at(9.1, UserOff(), both=True)
    call = await c.load()
    line = next(e for e in call.events if e.type == "turn")
    assert line.offset_ms - line.spoke_from_ms == 1200  # began 1.2 s before its message (7.9 s), not 8.5 (the cough)


async def test_d_siblings_leave_an_open_span_so_a_cut_after_the_stop_marks_the_reply(tmp_path):
    c = PipecatOrder(tmp_path)
    await c.at(1, BotOn(), both=True)
    await c.at(2, BotOff(), both=True)
    await c.at(3, Cut(), both=True)  # the agent is silent
    await c.ctx(4, ORDER_A1)
    call = await c.load()
    assert turns(call) == [("agent", 0, 1000, None)]


async def test_a_failure_giving_times_still_writes_the_messages(tmp_path, monkeypatch):
    from voiceregress.adapters.pipecat import recorder as module

    rec = module.CallRecorder(tmp_path, agent_name="clinic")
    monkeypatch.setattr(rec, "_speaking_times", lambda items: 1 / 0)
    await show(rec, SYSTEM, USER)
    await rec.cleanup()
    call = RecordingSource().load(rec.folder)
    assert [e.type for e in call.events] == ["turn"]
    assert any("speaking times" in g for g in call.gaps)


async def test_a_held_caller_line_is_on_disk_once_its_turn_ends(tmp_path):
    """With no voice detection the line waits for its turn's stop, and is written then, not at the next reply."""
    from voiceregress.adapters.pipecat import recorder as module

    user_on, user_off, _, _, _ = speaking()
    clock = FixedClock()
    rec = module.CallRecorder(tmp_path, agent_name="clinic", _clock=clock)
    await at(rec, clock, 1.0, user_on())
    await show_at(rec, clock, 2.0, SYSTEM, USER)  # Pipecat's order: the message before the turn's stop
    assert [e.type for e in RecordingSource().load(rec.folder).events] == []  # held for the stop
    await at(rec, clock, 2.1, user_off())
    held = RecordingSource().load(rec.folder)
    assert [(e.spoke_from_ms, e.spoke_to_ms) for e in held.events] == [(0, 1100)]


# Re-review of Milestone 27.
from pipecat.frames.frames import VADUserStartedSpeakingFrame as Heard  # noqa: E402
from pipecat.frames.frames import VADUserStoppedSpeakingFrame as Quiet  # noqa: E402


async def test_speech_that_opened_no_turn_is_not_the_next_lines_start(tmp_path):
    """A backchannel the turn strategy did not take (too few words), during the agent's reply."""
    c = PipecatOrder(tmp_path)
    await c.at(2.4, Heard(start_secs=0.2, timestamp=1002.4))
    await c.at(2.9, Quiet(stop_secs=0.2, timestamp=1002.9))  # "mm-hm", 2.2-2.7: no turn
    await c.at(8.0, Heard(start_secs=0.2, timestamp=1008.0))  # the line, from 7.8
    await c.at(8.1, UserOn())
    await c.at(9.0, Quiet(stop_secs=0.2, timestamp=1009.0))  # until 8.8
    await c.ctx(9.2, ORDER_U1)
    await c.at(9.2, UserOff())
    line = next(e for e in (await c.load()).events if e.type == "turn")
    assert (line.offset_ms - line.spoke_from_ms, line.offset_ms - line.spoke_to_ms) == (1400, 400)


async def test_a_turn_that_ends_before_its_speech_does_is_given_the_speechs_end(tmp_path):
    """A recogniser that decides the turn while voice detection still hears the caller."""
    c = PipecatOrder(tmp_path)
    await c.at(1.2, Heard(start_secs=0.2, timestamp=1001.2))
    await c.at(1.2, UserOn())
    await c.ctx(3.0, ORDER_U1)  # the turn ends first
    await c.at(3.0, UserOff())
    await c.at(3.6, Quiet(stop_secs=0.3, timestamp=1003.6))  # speech until 3.3
    line = next(e for e in (await c.load()).events if e.type == "turn")
    assert line.spoke_to_ms - line.spoke_from_ms == 2300  # 1.0 to 3.3


async def test_a_turn_that_ends_with_no_speech_end_falls_back_to_the_turns(tmp_path):
    c = PipecatOrder(tmp_path)
    await c.at(1.2, Heard(start_secs=0.2, timestamp=1001.2))
    await c.at(1.2, UserOn())
    await c.ctx(3.0, ORDER_U1)
    await c.at(3.1, UserOff())  # and the voice detection never says it stopped
    line = next(e for e in (await c.load()).events if e.type == "turn")
    assert line.spoke_to_ms - line.spoke_from_ms == 2100  # 1.0 to the turn's stop at 3.1


async def test_speech_resumed_just_before_the_last_turns_stop_starts_the_next_turn(tmp_path):
    c = PipecatOrder(tmp_path)
    await c.at(10.2, Heard(start_secs=0.2, timestamp=1010.2))
    await c.at(10.2, UserOn())
    await c.at(11.6, Quiet(stop_secs=0.2, timestamp=1011.6))
    await c.ctx(12.0, ORDER_U1)
    await c.at(12.0, UserOff())
    await c.at(12.1, Heard(start_secs=0.2, timestamp=1012.1))  # began 11.9, before the stop at 12.0
    await c.at(12.1, UserOn())
    await c.at(13.2, Quiet(stop_secs=0.2, timestamp=1013.2))
    await c.ctx(13.6, ORDER_U1, ORDER_U2)
    await c.at(13.6, UserOff())
    second = [e for e in (await c.load()).events if e.type == "turn"][1]
    assert (second.spoke_from_ms, second.spoke_to_ms) is not None and second.spoke_from_ms is not None
