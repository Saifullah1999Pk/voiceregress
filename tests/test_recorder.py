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
