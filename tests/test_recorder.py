"""The LiveKit recorder writes a folder the importer reads, and never disturbs the call."""

import asyncio
import json

import pytest

pytest.importorskip("livekit.agents")
from livekit.agents import llm

from voiceregress.adapters.livekit.recorder import record
from voiceregress.adapters.livekit.recording import RecordingSource


class FakeSession:
    def __init__(self):
        self.history = llm.ChatContext.empty()
        self.handlers = {}
        self.input = type("In", (), {"audio": None})()
        self.output = type("Out", (), {"audio": None})()

    def on(self, name, handler):
        self.handlers.setdefault(name, []).append(handler)

    def emit(self, name, event):
        for handler in self.handlers.get(name, []):
            handler(event)

    def say(self, role, text):
        message = llm.ChatMessage(role=role, content=[text])
        self.history.items.append(message)
        self.emit("conversation_item_added", type("Ev", (), {"item": message})())

    def tool(self, call_id, name, arguments, output):
        call = llm.FunctionCall(call_id=call_id, name=name, arguments=arguments)
        out = llm.FunctionCallOutput(call_id=call_id, name=name, output=output, is_error=False)
        self.history.items += [call, out]
        self.emit(
            "function_tools_executed", type("Ev", (), {"function_calls": [call], "function_call_outputs": [out]})()
        )


class FakeReport:
    def __init__(self, session):
        self.session = session

    def to_dict(self):
        return {"timestamp": 1797933600.0, "chat_history": self.session.history.to_dict(exclude_timestamp=False)}


class FakeJob:
    def __init__(self, session, report_error=None):
        self.callbacks = []
        self.session = session
        self.report_error = report_error
        self.room = type("Room", (), {"name": "order-room"})()

    def add_shutdown_callback(self, callback):
        self.callbacks.append(callback)

    def make_session_report(self, session):
        if self.report_error:
            raise self.report_error
        return FakeReport(session)

    def end(self):
        for callback in self.callbacks:
            asyncio.run(callback())


def a_call(tmp_path, **options):
    session = FakeSession()
    job = FakeJob(session, options.pop("report_error", None))
    session.say("user", "Bundu Khan, hello.")  # said before the recorder was attached
    folder = asyncio.run(
        record(
            job,
            session,
            tmp_path,
            agent_name="order-agent",
            agent_inputs={"job_id": "x"},
            agent_version="abc",
            audio=False,
            **options,
        )
    )
    session.say("assistant", "I'd like to order.")
    session.tool("c1", "confirm", '{"total": 5}', '{"ok": false}')
    return session, job, folder


def test_a_recorded_call_is_imported_whole(tmp_path):
    _, job, folder = a_call(tmp_path)
    assert folder.parent == tmp_path
    assert folder.name.startswith("order-room-")
    job.end()
    call = RecordingSource().load(folder)
    assert [e.type for e in call.events] == ["turn", "turn", "tool_call", "tool_result"]
    assert call.agent_inputs == {"job_id": "x"}
    assert call.source.agent_version == "abc"
    assert call.gaps == []


def test_what_happened_is_on_disk_before_the_call_ends(tmp_path):
    _, _, folder = a_call(tmp_path)
    call = RecordingSource().load(folder)  # the process stopped here
    assert [e.type for e in call.events] == ["turn", "turn", "tool_call", "tool_result"]
    assert any("did not finish" in g for g in call.gaps)


def test_a_recorder_error_leaves_the_call_alone_and_is_written_down(tmp_path):
    session, job, folder = a_call(tmp_path, report_error=RuntimeError("no report"))
    session.handlers["conversation_item_added"].insert(0, lambda ev: None)
    session.emit("conversation_item_added", object())  # an event the recorder cannot read: no exception here
    job.end()  # nor here
    call = RecordingSource().load(folder)
    assert any("no report" in g for g in call.gaps)
    assert any("session report" in g for g in call.gaps)
    assert [e.type for e in call.events] == ["turn", "turn", "tool_call", "tool_result"]


def test_a_folder_that_cannot_be_written_does_not_stop_the_call(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("x", encoding="utf-8")
    session = FakeSession()
    assert asyncio.run(record(FakeJob(session), session, blocked, agent_name="a", audio=False)) is None
    session.say("user", "Hello")


def test_two_calls_in_one_room_get_two_folders(tmp_path):
    first = a_call(tmp_path)[2]
    second = a_call(tmp_path)[2]
    assert first != second


def test_the_audio_is_recorded_with_caller_and_agent_apart(tmp_path):
    started = []

    class FakeRecorderIO:
        def __init__(self, agent_session):
            self.recording_started_at = 1797933501.0

        def record_input(self, audio):
            return ("recorded", audio)

        def record_output(self, audio):
            return ("recorded", audio)

        async def start(self, output_path):
            started.append(output_path)
            output_path.write_bytes(b"OggS")

        async def aclose(self):
            started.append("closed")

    session = FakeSession()
    session.input.audio, session.output.audio = "mic", "speaker"
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", audio=True, _recorder_io=FakeRecorderIO))
    session.say("user", "Hello")
    assert session.input.audio == ("recorded", "mic")
    assert session.output.audio == ("recorded", "speaker")
    job.end()
    assert started[-1] == "closed"
    call = RecordingSource().load(folder)
    assert [a.channel for a in call.audio] == ["caller", "agent"]
    assert json.loads((folder / "recording.json").read_text(encoding="utf-8"))["finished"] is True


def test_audio_that_cannot_be_recorded_is_left_as_it_was(tmp_path):
    class BrokenRecorderIO:
        def __init__(self, agent_session):
            pass

        def record_input(self, audio):
            return ("recorded", audio)

        def record_output(self, audio):
            return ("recorded", audio)

        async def start(self, output_path):
            raise OSError("no encoder")

    session = FakeSession()
    session.input.audio, session.output.audio = "mic", "speaker"
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", _recorder_io=BrokenRecorderIO))
    assert (session.input.audio, session.output.audio) == ("mic", "speaker")
    job.end()
    call = RecordingSource().load(folder)
    assert call.audio == []
    assert any("no encoder" in g for g in call.gaps)


class StartedRecorderIO:
    def __init__(self, agent_session):
        self.recording_started_at = None

    def record_input(self, audio):
        return ("recorded", audio)

    def record_output(self, audio):
        return ("recorded", audio)

    async def start(self, output_path):
        self.recording_started_at = 1797933501.0
        output_path.write_bytes(b"OggS")

    async def aclose(self):
        pass


def test_a_session_without_audio_is_left_alone(tmp_path):
    # the real RecorderIO: wrapping a missing output makes every reply wait for a playout that never comes
    session = FakeSession()
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a"))
    assert (session.input.audio, session.output.audio) == (None, None)
    errors = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert any("no audio" in e for e in errors)


def test_the_audio_is_found_when_the_process_stops_mid_call(tmp_path):
    session = FakeSession()
    session.input.audio, session.output.audio = "mic", "speaker"
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", _recorder_io=StartedRecorderIO))
    call = RecordingSource().load(folder)  # no job.end(): the process stopped
    assert [a.channel for a in call.audio] == ["caller", "agent"]


def test_reading_the_audio_streams_cannot_raise_into_the_call(tmp_path):
    class Unreadable:
        @property
        def audio(self):
            raise RuntimeError("closed")

        @audio.setter
        def audio(self, value):
            raise RuntimeError("closed")

    session = FakeSession()
    session.input = Unreadable()
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", _recorder_io=StartedRecorderIO))
    errors = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert any("closed" in e for e in errors)


def test_a_phone_number_in_the_room_name_stays_out_of_the_call_id(tmp_path):
    from voiceregress.store.redact import has_phone

    session = FakeSession()
    job = FakeJob(session)
    job.room.name = "call-_+923001234567_aB3x"  # LiveKit's room names for inbound phone calls
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", audio=False))
    assert not has_phone(folder.name)
    assert "923001234567" not in (folder / "recording.json").read_text(encoding="utf-8")


def test_the_errors_written_down_are_capped(tmp_path):
    session, _, folder = a_call(tmp_path)
    for _ in range(500):
        session.emit("conversation_item_added", object())
    errors = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert len(errors) <= 21
    assert "more" in errors[-1]


class FakeAgent:
    """The agent's own conversation: what its code adds with update_chat_ctx never reaches the session's history."""

    def __init__(self):
        self.chat_ctx = llm.ChatContext.empty()
        self.chat_ctx.add_message(role="system", content="You order food.")  # the instructions: never a note


def test_a_message_the_agents_code_added_is_recorded_once_and_imported_in_place(tmp_path):
    session = FakeSession()
    session.current_agent = FakeAgent()
    job = FakeJob(session)
    session.say("user", "Bundu Khan, hello.")
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", agent_inputs={}, audio=False))
    session.current_agent.chat_ctx.add_message(role="developer", content="You said nothing. Continue the call.")
    session.say("assistant", "I'd like to order.")
    session.tool("c1", "confirm", '{"total": 5}', '{"ok": false}')  # a second event: the note is not written twice
    job.end()
    lines = (folder / "events.jsonl").read_text(encoding="utf-8")
    assert lines.count("You said nothing") == 1 and "You order food" not in lines
    call = RecordingSource().load(folder)  # with LiveKit's report, which does not hold the note
    assert [e.type for e in call.events] == ["turn", "note", "turn", "tool_call", "tool_result"]
    assert call.events[1].role == "developer" and call.gaps == []


def test_reading_the_agents_conversation_never_reaches_the_call(tmp_path):
    session = FakeSession()
    session.current_agent = object()  # no chat_ctx: the recorder notes it and goes on
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", agent_inputs={}, audio=False))
    session.say("assistant", "Hello.")
    job.end()
    assert [e.type for e in RecordingSource().load(folder).events] == ["turn"]


class FakeGeminiModel:
    def __init__(self):
        self._thought_signatures = {}


def test_geminis_signatures_on_livekit_are_recorded_with_their_tool_calls(tmp_path):
    """LiveKit's Google plugin keeps them on the model, by tool call id; order-agent wraps two models (``models``)."""
    session = FakeSession()
    session.current_agent = FakeAgent()
    inner = FakeGeminiModel()
    session.current_agent.llm = type("Hedged", (), {"models": [inner]})()
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", agent_inputs={}, audio=False))
    inner._thought_signatures["c1"] = b"\x01call"
    session.tool("c1", "confirm", '{"total": 5}', '{"ok": false}')
    job.end()
    call = RecordingSource().load(folder)
    assert [(e.type, e.signature) for e in call.events if e.type == "tool_call"] == [("tool_call", "AWNhbGw=")]


def test_livekits_own_instructions_are_never_a_note(tmp_path):
    """LiveKit re-creates its instruction items (ids lk.*) with a new time on every update_chat_ctx."""
    session = FakeSession()
    session.current_agent = FakeAgent()
    job = FakeJob(session)
    session.say("user", "Hello?")
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", agent_inputs={}, audio=False))
    session.current_agent.chat_ctx.items.append(
        llm.ChatMessage(id="lk.agent_task.instructions.dynamic", role="system", content=["Current time: 10:00."])
    )
    session.current_agent.chat_ctx.add_message(role="developer", content="You said nothing.")
    session.say("assistant", "Sorry.")
    job.end()
    notes = [e.text for e in RecordingSource().load(folder).events if e.type == "note"]
    assert notes == ["You said nothing."]


class NoAgentYet(FakeSession):
    @property
    def current_agent(self):
        raise RuntimeError("AgentSession isn't running")


def test_a_session_with_no_agent_running_is_left_alone(tmp_path):
    session = NoAgentYet()
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", agent_inputs={}, audio=False))
    session.say("assistant", "Hello.")  # must not raise into the call
    job.end()
    assert RecordingSource().load(folder).gaps == []


def lines_of(folder):
    return [json.loads(line) for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]


def test_one_item_that_cannot_be_written_stops_nothing_else(tmp_path):
    session = FakeSession()
    session.say("user", "Hello?")
    session.history.items.append(object())  # an item the recorder cannot write, there before it started
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", audio=False))
    session.say("assistant", "Bundu Khan.")  # still recorded: the handlers were attached
    call = llm.FunctionCall(call_id="c1", name="confirm", arguments="{}")
    session.emit(
        "function_tools_executed",
        type("Ev", (), {"function_calls": [object(), call], "function_call_outputs": []})(),
    )
    texts = [line.get("content") for line in lines_of(folder)]
    assert ["Hello?"] in texts and ["Bundu Khan."] in texts
    assert "c1" in [line.get("call_id") for line in lines_of(folder)]  # the rest of its batch too
    errors = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert [e.split(":")[0] for e in errors] == ["writing the session's history", "writing tool calls"]


def test_items_livekit_adds_without_an_event_are_written_during_the_call(tmp_path):
    """LiveKit 1.9 puts a late tool result (``<id>_final``: after an interruption or ``ctx.update()``) and changes of
    instructions straight into the history, with no item event."""
    session, _, folder = a_call(tmp_path)
    late = llm.FunctionCall(call_id="c1_final", name="confirm", arguments="{}")
    out = llm.FunctionCallOutput(call_id="c1_final", name="confirm", output='{"ok": true}', is_error=False)
    session.history.items += [late, out]
    session.emit("tool_execution_updated", object())  # LiveKit's event when the tool ends
    ids = [line.get("call_id") for line in lines_of(folder)]
    assert ids.count("c1_final") == 2  # on disk before the call ends
    session.say("assistant", "Done.")
    assert [line.get("call_id") for line in lines_of(folder)].count("c1_final") == 2  # and written once
    call = RecordingSource().load(folder)  # the process stopped here: no report
    assert [e.ok for e in call.events if e.type == "tool_result"] == [False, True]


def test_agent_inputs_that_are_not_plain_json_are_written_as_text(tmp_path):
    from datetime import datetime
    from pathlib import Path

    session = FakeSession()
    inputs = {"menu": Path("menu.yaml"), "at": datetime(2026, 12, 24, 9, 30)}
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", agent_inputs=inputs, audio=False))
    assert folder is not None
    call = RecordingSource().load(folder)
    assert call.agent_inputs == {"menu": "menu.yaml", "at": "2026-12-24 09:30:00"}
    assert "recorder error: agent inputs written as text: menu, at" in call.gaps  # a replay may need the real ones


@pytest.mark.parametrize("room", ["../../elsewhere/_x", "---", "a b/c"])
def test_any_room_name_gives_a_folder_inside_the_one_given_named_as_its_call(tmp_path, room):
    session = FakeSession()
    job = FakeJob(session)
    job.room.name = room
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", audio=False))
    assert folder.parent == tmp_path
    assert RecordingSource().load(folder).call_id == folder.name  # a valid call id


def test_a_second_call_in_the_same_second_gets_its_own_folder(tmp_path, monkeypatch):
    import voiceregress.adapters.folder_writer as writer

    class Frozen(writer.datetime):
        @classmethod
        def now(cls, tz=None):
            return writer.datetime(2026, 12, 24, 9, 30, tzinfo=tz)

    monkeypatch.setattr(writer, "datetime", Frozen)
    first, second = a_call(tmp_path)[2], a_call(tmp_path)[2]
    assert (first.name, second.name) == ("order-room-20261224-093000", "order-room-20261224-093000-2")


def test_recording_json_is_replaced_whole_or_not_at_all(tmp_path, monkeypatch):
    import voiceregress.adapters.folder_writer as writer

    session, _, folder = a_call(tmp_path)
    before = (folder / "recording.json").read_text(encoding="utf-8")

    def fails(*_):
        raise OSError("disk full")

    monkeypatch.setattr(writer.os, "replace", fails)
    session.emit("conversation_item_added", object())  # an error to write down: the write fails, the call goes on
    assert (folder / "recording.json").read_text(encoding="utf-8") == before


def test_a_long_error_is_cut(tmp_path):
    session, _, folder = a_call(tmp_path)

    class Unreadable:
        @property
        def item(self):
            raise RuntimeError("x" * 1000)

    session.emit("conversation_item_added", Unreadable())
    [error] = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert len(error) == 300


class ClosingFails(StartedRecorderIO):
    async def aclose(self):
        raise OSError("encoder gone")


def test_an_error_closing_the_audio_never_reaches_the_call(tmp_path):
    session = FakeSession()
    session.input.audio, session.output.audio = "mic", "speaker"
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", _recorder_io=ClosingFails))
    job.end()
    assert any("closing the audio" in g and "encoder gone" in g for g in RecordingSource().load(folder).gaps)


def test_audio_that_cannot_be_put_back_never_reaches_the_call(tmp_path):
    class Locked:
        def __init__(self):
            self.__dict__["audio"] = "mic"

        def __setattr__(self, name, value):
            raise RuntimeError("locked")

    session = FakeSession()
    session.input, session.output.audio = Locked(), "speaker"
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", _recorder_io=StartedRecorderIO))
    errors = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert [e.split(":")[0] for e in errors] == ["starting the audio", "putting the call's audio back"]


def test_a_session_with_audio_one_way_only_is_left_alone(tmp_path):
    session = FakeSession()
    session.input.audio = "mic"  # no output: wrapping it would make every reply wait
    asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", _recorder_io=StartedRecorderIO))
    assert (session.input.audio, session.output.audio) == ("mic", None)


def test_errors_attaching_to_the_session_or_the_job_never_reach_the_call(tmp_path):
    class Refuses(FakeSession):
        def on(self, name, handler):
            if name == "conversation_item_added":
                raise ValueError(f"no event {name}")
            super().on(name, handler)

    session = Refuses()
    job = FakeJob(session)
    job.add_shutdown_callback = lambda callback: (_ for _ in ()).throw(RuntimeError("job is over"))
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", audio=False))
    session.say("user", "Hello?")
    session.tool("c1", "confirm", "{}", '{"ok": true}')  # the other handlers were still attached
    call = RecordingSource().load(folder)
    assert [e.type for e in call.events] == ["turn", "tool_call", "tool_result"]
    assert any("conversation_item_added" in g for g in call.gaps)
    assert any("registering the end of the call" in g for g in call.gaps)


def late_result(session):
    """A tool's late result, put in the history with no event, as LiveKit does."""
    late = llm.FunctionCall(call_id="c1_final", name="confirm", arguments="{}")
    session.history.items += [
        late,
        llm.FunctionCallOutput(call_id="c1_final", name="confirm", output="ok", is_error=False),
    ]


@pytest.mark.parametrize("then", ["a line", "a tool batch", "the end of the call"])
def test_items_added_with_no_event_are_written_at_the_next_event(tmp_path, then):
    session, job, folder = a_call(tmp_path)
    late_result(session)
    if then == "a line":
        session.say("assistant", "Done.")
    elif then == "a tool batch":
        session.tool("c2", "note", "{}", "done")
    else:
        job.end()
    lines = lines_of(folder)
    assert [line.get("call_id") for line in lines].count("c1_final") == 2
    if then != "the end of the call":  # in the history's order: a clock may give them the same time
        assert [line.get("call_id") or line["content"][0] for line in lines][4:] == [
            "c1_final",
            "c1_final",
            "Done." if then == "a line" else "c2",
            *([] if then == "a line" else ["c2"]),
        ]


def test_each_item_is_written_once(tmp_path):
    _, job, folder = a_call(tmp_path)
    job.end()
    ids = [line["id"] for line in lines_of(folder)]
    assert len(ids) == len(set(ids)) == 4


def test_what_was_said_before_the_recorder_started_is_on_disk_at_once(tmp_path):
    session = FakeSession()
    session.say("user", "Hello?")
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", audio=False))
    assert [line.get("content") for line in lines_of(folder)] == [["Hello?"]]  # before any event


def test_a_tool_batch_is_written_from_its_event(tmp_path):
    session, _, folder = a_call(tmp_path)
    call = llm.FunctionCall(call_id="c2", name="note", arguments="{}")
    out = llm.FunctionCallOutput(call_id="c2", name="note", output="done", is_error=False)
    session.emit(
        "function_tools_executed", type("Ev", (), {"function_calls": [call], "function_call_outputs": [out]})()
    )
    assert [line.get("type") for line in lines_of(folder) if line.get("call_id") == "c2"] == [
        "function_call",
        "function_call_output",
    ]


def test_events_and_files_the_recorder_cannot_use_never_reach_the_call(tmp_path):
    session, job, folder = a_call(tmp_path)
    session.emit("function_tools_executed", object())  # no calls, no outputs
    (folder / "events.jsonl").unlink()
    (folder / "events.jsonl").mkdir()  # the next write fails
    session.say("assistant", "Still here.")
    job.end()
    errors = json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"]
    assert {e.split(":")[0] for e in errors} >= {"writing tool calls", "writing a conversation item"}


def test_a_history_that_cannot_be_read_never_reaches_the_call(tmp_path):
    class NoHistory(FakeSession):
        @property
        def history(self):
            raise RuntimeError("closed")

        @history.setter
        def history(self, value):
            pass

    session = NoHistory()
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", audio=False))
    session.emit("conversation_item_added", type("Ev", (), {"item": llm.ChatMessage(role="user", content=["Hi."])})())
    job.end()
    call = RecordingSource().load(folder)
    assert [e.text for e in call.events] == ["Hi."]
    assert any("reading the session's history" in g for g in call.gaps)


def test_a_tool_batch_livekit_puts_in_the_history_after_its_event_is_written_once(tmp_path):
    """LiveKit fires ``function_tools_executed`` first and then adds the batch to the history."""
    session, job, folder = a_call(tmp_path)
    call = llm.FunctionCall(call_id="c2", name="note", arguments="{}")
    out = llm.FunctionCallOutput(call_id="c2", name="note", output="done", is_error=False)
    session.emit(
        "function_tools_executed", type("Ev", (), {"function_calls": [call], "function_call_outputs": [out]})()
    )
    session.history.items += [call, out]
    session.say("assistant", "Noted.")
    job.end()
    ids = [line["id"] for line in lines_of(folder)]
    assert len(ids) == len(set(ids)) == 7


def test_signatures_are_found_on_the_sessions_model_once_and_only_as_bytes(tmp_path):
    """AgentSession(llm=google.LLM()) with an Agent of no model of its own is LiveKit's usual setup."""
    session = FakeSession()
    session.current_agent = FakeAgent()
    shared, other = FakeGeminiModel(), FakeGeminiModel()
    session.llm, session.current_agent.llm = shared, type("Hedged", (), {"models": [other]})()
    other._thought_signatures["c1"] = b"\x01call"  # the same call in two stores: written once
    job = FakeJob(session)
    folder = asyncio.run(record(job, session, tmp_path, agent_name="a", agent_inputs={}, audio=False))
    shared._thought_signatures.update({"c1": b"\x01call", "c2": "not bytes"})
    session.tool("c1", "confirm", "{}", "{}")
    session.tool("c2", "confirm", "{}", "{}")
    job.end()
    kinds = [line["type"] for line in lines_of(folder)]
    assert kinds.count("thought_signature") == 1
    assert json.loads((folder / "recording.json").read_text(encoding="utf-8"))["errors"] == []


# Milestone 25: LiveKit's resampler (soxr) sets up its FFT cache on first use with no lock; two threads doing it at
# once abort the process ("Assertion failed: LSX_FFT_BR == NULL"). warm_up does it once, before calls.
def test_warm_up_runs_the_resampler_once_for_each_common_rate():
    from voiceregress.adapters.livekit.recorder import WARM_RATES, warm_up

    made, pushed = [], []

    class Counting:
        def __init__(self, source, target, num_channels, quality):
            made.append((source, target, num_channels))
            self.pushed = 0

        def push(self, frame):
            assert frame.sample_rate == made[-1][0] and frame.samples_per_channel == made[-1][0] // 10
            pushed.append(frame.sample_rate)
            return []

        def flush(self):
            return []

    assert warm_up(_resampler=Counting) is True
    assert set(made) == {(s, t, 1) for s, t in WARM_RATES}
    assert sorted(pushed) == sorted(s for s, _, _ in made)
    assert (48000, 16000) in WARM_RATES and (24000, 48000) in WARM_RATES


def test_warm_up_with_livekits_own_resampler():
    from voiceregress.adapters.livekit.recorder import warm_up

    assert warm_up() is True


def test_a_warm_up_that_fails_is_logged_and_never_raised(caplog):
    from voiceregress.adapters.livekit.recorder import warm_up

    def broken(*_args, **_kwargs):
        raise RuntimeError("no native library")

    assert warm_up(_resampler=broken) is False
    assert "no native library" in caplog.text


def test_record_warms_the_resampler_before_the_audio(tmp_path):
    order = []

    class Recorder:
        def __init__(self, agent_session):
            order.append("recorder")
            self.recording_started_at = 1797933501.0

        def record_input(self, audio):
            return audio

        def record_output(self, audio):
            return audio

        async def start(self, output_path):
            output_path.write_bytes(b"OggS")

        async def aclose(self):
            pass

    session = FakeSession()
    session.input.audio, session.output.audio = "mic", "speaker"
    asyncio.run(
        record(
            FakeJob(session),
            session,
            tmp_path,
            agent_name="a",
            _recorder_io=Recorder,
            _warm=lambda: order.append("warm"),
        )
    )
    assert order == ["warm", "recorder"]


def test_a_warm_up_that_raises_does_not_stop_the_recording(tmp_path):
    def boom():
        raise RuntimeError("boom")

    session = FakeSession()
    folder = asyncio.run(record(FakeJob(session), session, tmp_path, agent_name="a", audio=False, _warm=boom))
    assert folder is not None and (folder / "recording.json").exists()


def test_warm_up_warms_every_quality_and_works_as_livekits_prewarm():
    from livekit import rtc

    from voiceregress.adapters.livekit.recorder import WARM_RATES, warm_up

    made = []

    class Counting:
        def __init__(self, source, target, num_channels, quality):
            made.append((source, target, quality))

        def push(self, frame):
            return []

        def flush(self):
            return []

    assert warm_up(object(), _resampler=Counting) is True  # LiveKit calls prewarm_fnc(proc)
    qualities = {q for _, _, q in made}
    assert qualities == set(rtc.AudioResamplerQuality)
    assert len(made) == len(WARM_RATES) * len(qualities)
