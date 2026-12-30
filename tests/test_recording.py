"""A LiveKit recording folder becomes a call record, with no agent code."""

import json

import pytest

from voiceregress.adapters.livekit.recording import RECORDER, RecordingSource
from voiceregress.schema.base import SchemaError
from voiceregress.schema.calls import ToolCallEvent, ToolResultEvent, TurnEvent

T0 = 1797933500.0


def item(kind, at, **fields):
    return {"id": f"item_{at}_{kind}", "type": kind, "created_at": T0 + at, **fields}


def say(role, text, at, **fields):
    return item("message", at, **{"role": role, "content": [text], "interrupted": False, "extra": {}, **fields})


ITEMS = [
    say("system", "You are a customer.", 0),
    say("user", "Bundu Khan, hello.", 2.5, transcript_confidence=0.9),
    say("assistant", "I'd like to order.", 3, interrupted=True),
    item("function_call", 4, call_id="c1", name="confirm", arguments='{"total": 1750}'),
    item(
        "function_call_output",
        4.2,
        call_id="c1",
        name="confirm",
        output='{"ok": false, "message": "Not done"}',
        is_error=False,
    ),
    item("function_call", 5, call_id="c2", name="add", arguments="{not json"),
    item("function_call_output", 5.1, call_id="c2", name="add", output="boom", is_error=True),
    item("function_call", 6, call_id="c3", name="note", arguments="{}"),
    item("function_call_output", 6.1, call_id="c3", name="note", output="done", is_error=False),
    item("agent_handoff", 7, old_agent_id=None, new_agent_id="a"),
    say("user", "It is 1,750.", 8),
]


@pytest.fixture
def folder(tmp_path):
    def write(*, report=True, events=None, audio=True, **recording):
        path = tmp_path / "room-1-20261222-150000"
        path.mkdir(exist_ok=True)
        meta = {
            "recorder": RECORDER,
            "call_id": "room-1-20261222-150000",
            "agent_name": "order-agent",
            "agent_version": "fc56223",
            "agent_inputs": {"job_id": "x"},
            "started_at": T0,
            "audio_started_at": T0 + 1 if audio else None,
            "finished": True,
            "errors": [],
            **recording,
        }
        (path / "recording.json").write_text(json.dumps(meta), encoding="utf-8")
        if report:
            body = {"room": "room-1", "timestamp": T0 + 9, "chat_history": {"items": ITEMS}, "events": []}
            (path / "session_report.json").write_text(json.dumps(body), encoding="utf-8")
        lines = ITEMS if events is None else events
        (path / "events.jsonl").write_text("".join(json.dumps(i) + "\n" for i in lines), encoding="utf-8")
        if audio:
            (path / "audio.ogg").write_bytes(b"OggS fake")
        return path

    return write


def test_a_recording_becomes_a_call_record(folder):
    call = RecordingSource().load(folder())
    assert call.call_id == "room-1-20261222-150000"
    assert call.source.framework == "livekit"
    assert call.source.agent_name == "order-agent"
    assert call.source.agent_version == "fc56223"
    assert call.agent_inputs == {"job_id": "x"}
    kinds = [(e.type, getattr(e, "speaker", None) or getattr(e, "name", None)) for e in call.events]
    assert kinds[0] == ("turn", "caller")
    assert [k for k, _ in kinds] == ["turn", "turn", "tool_call", "tool_result"] * 1 + [
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_result",
        "turn",
    ]
    assert call.events[0].offset_ms == 2500
    assert call.events[1].interrupted is True
    assert call.ended_at.timestamp() == pytest.approx(T0 + 9, abs=0.001)  # the report's time
    assert call.gaps == []


def test_tool_results_say_honestly_whether_the_tool_succeeded(folder):
    events = RecordingSource().load(folder()).events
    calls = [e for e in events if isinstance(e, ToolCallEvent)]
    results = [e for e in events if isinstance(e, ToolResultEvent)]
    assert calls[0].arguments == {"total": 1750}
    assert calls[1].arguments == {"invalid_json": "{not json"}
    assert [r.ok for r in results] == [False, False, True]  # a refusal ({"ok": false}) and an error both fail
    assert results[0].content == '{"ok": false, "message": "Not done"}'


def test_the_callers_audio_is_referenced_with_its_place_in_the_call(folder):
    call = RecordingSource().load(folder())
    caller, agent = call.audio
    assert (caller.channel, caller.track, agent.channel, agent.track) == ("caller", 0, "agent", 1)
    assert caller.start_offset_ms == 1000
    assert caller.sample_rate == 48000
    assert len(caller.sha256) == 64
    assert caller.file.endswith("audio.ogg")


def test_without_audio_the_record_says_so(folder):
    call = RecordingSource().load(folder(audio=False))
    assert call.audio == []


def test_without_the_report_the_lines_written_during_the_call_are_used(folder):
    call = RecordingSource().load(folder(report=False, finished=False, errors=["RuntimeError: disk full"]))
    assert [e.type for e in call.events][:2] == ["turn", "turn"]
    assert any("session report" in g for g in call.gaps)
    assert any("did not finish" in g for g in call.gaps)
    assert any("disk full" in g for g in call.gaps)


def test_an_item_written_twice_during_the_call_counts_once(folder):
    call = RecordingSource().load(folder(report=False, events=[*ITEMS, ITEMS[1]]))
    assert sum(isinstance(e, TurnEvent) and e.speaker == "caller" for e in call.events) == 2


def test_a_tool_call_without_its_output_has_no_result(folder):
    call = RecordingSource().load(folder(report=False, events=ITEMS[:4]))
    assert call.events[-1].type == "tool_call"
    assert any("no result" in g for g in call.gaps)


@pytest.mark.parametrize("damage", ["missing", "not json", "newer"])
def test_a_folder_that_is_not_a_recording_is_refused(folder, damage):
    path = folder()
    if damage == "missing":
        (path / "recording.json").unlink()
    elif damage == "not json":
        (path / "recording.json").write_text("{", encoding="utf-8")
    else:
        (path / "recording.json").write_text(
            json.dumps({"recorder": "voiceregress 9", "call_id": "../x"}), encoding="utf-8"
        )
    with pytest.raises(SchemaError):
        RecordingSource().load(path)


def test_the_importer_needs_no_livekit():
    import ast
    from pathlib import Path

    import voiceregress.adapters.folder as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    assert not any(str(name).startswith(("livekit", "pipecat")) for name in names)


@pytest.mark.parametrize("report", ['{"chat_history": {"items": [', "[1, 2]"])
def test_a_damaged_report_falls_back_to_what_was_written_during_the_call(folder, report):
    path = folder()
    (path / "session_report.json").write_text(report, encoding="utf-8")
    call = RecordingSource().load(path)
    assert len(call.events) == len(RecordingSource().load(folder()).events)
    assert any("session report could not be read" in g for g in call.gaps)


def test_items_that_cannot_be_read_are_skipped_and_listed(folder):
    broken = [
        say("user", "Hello.", 1),
        item("function_call", 2, name="confirm", arguments="{}"),  # no call_id
        {"id": "x", "type": "message", "role": "user", "content": ["Later."], "created_at": None},
        "not an item",
        say("assistant", "Hi.", 3),
    ]
    call = RecordingSource().load(folder(report=False, events=broken))
    assert [e.text for e in call.events if isinstance(e, TurnEvent)] == ["Hello.", "Later.", "Hi."]
    assert any("could not be read" in g for g in call.gaps)


def test_a_newer_recording_is_refused_by_its_format_name(folder):
    path = folder()
    (path / "recording.json").write_text(json.dumps({"recorder": "voiceregress 9", "renamed": 1}), encoding="utf-8")
    with pytest.raises(SchemaError, match="voiceregress 9"):
        RecordingSource().load(path)


def test_lines_said_before_the_recorder_started_keep_their_place(folder):
    call = RecordingSource().load(folder(started_at=T0 + 5))
    offsets = [e.offset_ms for e in call.events]
    assert offsets == sorted(offsets)
    assert offsets[0] < offsets[1]


def test_a_folder_names_its_framework(folder):
    call = RecordingSource().load(folder(framework="pipecat", audio=False))
    assert call.source.framework == "pipecat"
    assert RecordingSource().load(folder()).source.framework == "livekit"  # folders written before the field


def test_a_callers_wav_is_referenced_with_its_own_rate(folder):
    import wave

    path = folder(audio=False, framework="pipecat")
    with wave.open(str(path / "caller.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(b"\0\0" * 1600)
    meta = json.loads((path / "recording.json").read_text(encoding="utf-8"))
    (path / "recording.json").write_text(json.dumps({**meta, "audio_started_at": T0 + 2}), encoding="utf-8")
    [ref] = RecordingSource().load(path).audio
    assert (ref.channel, ref.sample_rate, ref.track, ref.start_offset_ms) == ("caller", 16000, None, 2000)


def test_a_folder_with_no_conversation_says_so(folder):
    path = folder(report=False, events=[], audio=False, framework="pipecat")
    assert any("no conversation" in g for g in RecordingSource().load(path).gaps)


def test_a_livekit_call_does_not_say_its_steps_are_out_of_order(folder):
    assert RecordingSource().load(folder()).steps_in_order is None


def test_messages_the_agents_code_added_are_notes_in_place(folder):
    """order-agent adds a developer message when the agent said nothing; a replay without it may never fail again."""
    nudge = say("developer", "You said nothing. Continue the call.", 6)
    for report in (False, True):  # LiveKit's report does not hold it: it comes from what was written during the call
        events = [*ITEMS[:5], nudge, *ITEMS[5:]]
        call = RecordingSource().load(folder(events=events, report=report))
        notes = [e for e in call.events if e.type == "note"]
        assert [(n.role, n.text) for n in notes] == [("developer", "You said nothing. Continue the call.")]
        assert not any("added during the call" in g for g in call.gaps)
        assert "You are a customer." not in [n.text for n in notes]  # the instructions before the call stay out


def test_lines_that_cannot_be_read_are_counted(folder):
    path = folder(report=False)
    lines = (path / "events.jsonl").read_text(encoding="utf-8").splitlines()
    lines.insert(2, '{"id": "broken", "type": "mess')  # a write that failed half-way
    (path / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    call = RecordingSource().load(path)
    assert "1 line(s) of events.jsonl could not be read" in call.gaps
    assert len(call.events) == len(RecordingSource().load(folder(report=False)).events)


def test_a_tool_result_without_its_call_is_listed(folder):
    orphan = item("function_call_output", 7.5, call_id="c9", name="confirm", output="done", is_error=False)
    call = RecordingSource().load(folder(report=False, events=[*ITEMS, orphan]))
    assert not any(getattr(e, "call_id", None) == "c9" for e in call.events)
    assert any("c9" in g and "no tool call" in g for g in call.gaps)


def test_a_change_of_instructions_during_the_call_is_listed(folder):
    first = item("agent_config_update", 1, instructions="You order food.", tools_added=["confirm"])
    later = item("agent_config_update", 5.5, instructions="Ask for the total.")
    assert RecordingSource().load(folder(events=[first, *ITEMS], report=False)).gaps == [  # every call starts with one
        "no session report: built from what was written during the call"
    ]
    for report in (True, False):
        path = folder(events=[first, *ITEMS[:5], later, *ITEMS[5:]], report=report)
        if report:
            body = json.loads((path / "session_report.json").read_text(encoding="utf-8"))
            body["chat_history"]["items"] = [first, *ITEMS[:5], later, *ITEMS[5:]]
            (path / "session_report.json").write_text(json.dumps(body), encoding="utf-8")
        gaps = RecordingSource().load(path).gaps
        assert any("instructions or tools changed during the call" in g for g in gaps)


@pytest.mark.parametrize("damage", ["missing", "empty"])
def test_audio_that_was_started_but_is_not_there_is_listed(folder, damage):
    path = folder()
    if damage == "missing":
        (path / "audio.ogg").unlink()
    else:
        (path / "audio.ogg").write_bytes(b"")
    call = RecordingSource().load(path)
    assert call.audio == []
    assert any("audio" in g and damage in g for g in call.gaps)


def test_without_the_report_the_call_ends_at_its_last_item(folder):
    call = RecordingSource().load(folder(report=False))
    assert call.ended_at.timestamp() == pytest.approx(T0 + 8, abs=0.001)


def test_items_written_out_of_order_are_put_in_order(folder):
    call = RecordingSource().load(folder(report=False, events=ITEMS[::-1]))
    assert [e.offset_ms for e in call.events] == sorted(e.offset_ms for e in call.events)
    assert call.events[0].text == "Bundu Khan, hello."


def test_a_line_that_was_not_cut_off_says_nothing_about_it(folder):
    """``interrupted: false`` is left out, so the hashes of tests drafted before the field existed stay the same."""
    assert RecordingSource().load(folder()).events[0].interrupted is None


@pytest.mark.parametrize(
    ("output", "ok"), [('{"success": false}', False), ('{"ok": true}', True), ('["ok", false]', True), ("", True)]
)
def test_what_a_tool_answered_decides_whether_it_failed(folder, output, ok):
    events = [
        *ITEMS[:3],
        item("function_call", 4, call_id="c1", name="confirm", arguments="{}"),
        item("function_call_output", 4.2, call_id="c1", name="confirm", output=output, is_error=False),
    ]
    [result] = [
        e for e in RecordingSource().load(folder(report=False, events=events)).events if e.type == "tool_result"
    ]
    assert result.ok is ok


def test_arguments_that_are_json_but_not_an_object_are_invalid(folder):
    events = [*ITEMS[:3], item("function_call", 4, call_id="c1", name="confirm", arguments="[1750]")]
    [call] = [e for e in RecordingSource().load(folder(report=False, events=events)).events if e.type == "tool_call"]
    assert call.arguments == {"invalid_json": "[1750]"}


def test_audio_without_its_start_time_is_not_referenced(folder):
    path = folder(audio_started_at=None)
    assert (path / "audio.ogg").exists()
    assert RecordingSource().load(path).audio == []


def test_a_report_whose_items_are_not_a_list_is_not_used(folder):
    path = folder()
    (path / "session_report.json").write_text(json.dumps({"chat_history": {"items": 5}}), encoding="utf-8")
    call = RecordingSource().load(path)
    assert len(call.events) == len(RecordingSource().load(folder()).events)
    assert any("session report could not be read" in g for g in call.gaps)


def test_an_item_written_twice_counts_as_written_last(folder):
    """A realtime model's tool call is in the history when the tool starts (so the recorder may write it then) and
    comes again, as LiveKit last made it, with the tool batch."""
    early = item("function_call", 4, call_id="c1", name="confirm", arguments="{}")
    events = [*ITEMS[:3], early, *ITEMS[3:]]
    [call] = [
        e
        for e in RecordingSource().load(folder(report=False, events=events)).events
        if isinstance(e, ToolCallEvent) and e.id == "c1"
    ]
    assert call.arguments == {"total": 1750}


def test_a_new_agent_starting_is_not_a_change_of_instructions(folder):
    """LiveKit puts a handoff, then the new agent's instructions, in the history at each change of agent (at the start,
    at a handoff, when an agent task ends): only a change with no handoff before it is one the record lacks."""
    handoff = item("agent_handoff", 5.4, old_agent_id="a", new_agent_id="b")
    config = item("agent_config_update", 5.5, instructions="You take payments.")
    events = [*ITEMS[:5], handoff, config, *ITEMS[5:]]
    gaps = RecordingSource().load(folder(events=events, report=False)).gaps
    assert not any("instructions or tools changed" in g for g in gaps)


def test_a_tool_call_the_report_lacks_comes_from_what_was_written_during_the_call(folder):
    """An interrupted realtime turn puts only the tool's output in the history; the call was written as it came."""
    path = folder()
    body = json.loads((path / "session_report.json").read_text(encoding="utf-8"))
    body["chat_history"]["items"] = [i for i in ITEMS if i.get("call_id") != "c3" or i["type"] != "function_call"]
    (path / "session_report.json").write_text(json.dumps(body), encoding="utf-8")
    call = RecordingSource().load(path)
    assert [e.name for e in call.events if isinstance(e, ToolCallEvent)] == ["confirm", "add", "note"]
    assert call.gaps == []


def test_a_line_that_is_json_but_not_an_item_is_counted(folder):
    path = folder(report=False)
    with (path / "events.jsonl").open("a", encoding="utf-8") as file:
        file.write("[1, 2]\n")
    assert "1 line(s) of events.jsonl could not be read" in RecordingSource().load(path).gaps


def test_items_without_an_id_never_take_the_place_of_one_with_a_number_for_id(folder):
    lines = [{**say("user", "Hello.", 1), "id": "1"}, {k: v for k, v in say("user", "Again.", 2).items() if k != "id"}]
    call = RecordingSource().load(folder(report=False, events=lines))
    assert [e.text for e in call.events] == ["Hello.", "Again."]


def test_a_tool_call_the_report_lacks_with_no_output_stays_out(folder):
    """A call LiveKit turned down before it ran never entered the model's history: the record holds what it saw."""
    refused = item("function_call", 7.2, call_id="c8", name="cancel", arguments="{}")
    call = RecordingSource().load(folder(events=[*ITEMS, refused]))
    assert "c8" not in [e.id for e in call.events if isinstance(e, ToolCallEvent)]
    assert call.gaps == []


def test_a_tool_that_raised_is_told_from_one_that_refused(folder):
    events = RecordingSource().load(folder()).events
    raised = {e.call_id: getattr(e, "raised", None) for e in events if isinstance(e, ToolResultEvent)}
    assert raised == {"c1": None, "c2": True, "c3": None}  # c1 answered {"ok": false}; c2 raised (is_error)


def signature(at, data, **bookmark):
    return {
        "id": f"sig_{at}",
        "type": "thought_signature",
        "created_at": T0 + at,
        "signature": data,
        "bookmark": bookmark,
    }


def test_a_signature_goes_to_one_agent_reply_whose_text_it_names(folder):
    lines = [
        signature(0.5, "AAAA", text="Okay.  Which\ntime"),  # before the caller's "Okay.", which it also starts
        say("user", "Okay.", 1),
        say("assistant", "Okay. Which time would suit you?", 2),
        say("assistant", "Okay. Which time would suit you?", 3),
        signature(3.5, "", text=""),
        say("assistant", "Anything else?", 4),
    ]
    events = RecordingSource().load(folder(report=False, events=lines)).events
    assert [(e.speaker, e.signature) for e in events] == [
        ("caller", None),
        ("agent", "AAAA"),
        ("agent", None),
        ("agent", None),
    ]


def test_a_tool_calls_first_signature_is_kept(folder):
    lines = [
        *ITEMS[:4],
        signature(4.1, "AAAA", function_call="c1"),
        signature(4.15, "BBBB", function_call="c1"),
        *ITEMS[4:5],
    ]
    [call] = [e for e in RecordingSource().load(folder(report=False, events=lines)).events if e.type == "tool_call"]
    assert call.signature == "AAAA"


def test_a_signature_that_is_not_text_and_a_message_in_another_role_are_left_out(folder):
    lines = [*ITEMS[:4], signature(4.1, 1234, function_call="c1"), *ITEMS[4:5], say("critic", "Too slow.", 4.5)]
    call = RecordingSource().load(folder(report=False, events=lines))
    assert [e.signature for e in call.events if e.type == "tool_call"] == [None]
    assert not [e for e in call.events if e.type == "note"]


# Milestone 25: when each speaker spoke, from LiveKit's message metrics.
def spoken(text_role, frm, to, **metrics):
    return {"started_speaking_at": T0 + frm, "stopped_speaking_at": T0 + to, **metrics}


def timed(items, times):
    """``times``: message text -> metrics."""
    out = []
    for i in items:
        text = (i.get("content") or [None])[0]
        out.append({**i, "metrics": times[text]} if text in times else i)
    return out


def write_timed(folder, times, **recording):
    path = folder(**recording)
    items = timed(ITEMS, times)
    body = {"room": "room-1", "timestamp": T0 + 9, "chat_history": {"items": items}, "events": []}
    (path / "session_report.json").write_text(json.dumps(body), encoding="utf-8")
    (path / "events.jsonl").write_text("".join(json.dumps(i) + "\n" for i in items), encoding="utf-8")
    return path


def test_each_turn_keeps_when_it_was_spoken(folder):
    times = {
        "Bundu Khan, hello.": spoken("user", 0.8, 2.0, transcription_delay=0.3),
        "I'd like to order.": spoken("assistant", 3.5, 4.0, e2e_latency=1.5),
    }
    call = RecordingSource().load(write_timed(folder, times))
    turns = [e for e in call.events if isinstance(e, TurnEvent)]
    assert [(t.spoke_from_ms, t.spoke_to_ms) for t in turns] == [(800, 2000), (3500, 4000), (None, None)]
    assert turns[0].offset_ms == 2500 and call.started_at.timestamp() == pytest.approx(T0, abs=0.001)


def test_speech_before_the_first_item_moves_the_start_of_the_call(folder):
    call = RecordingSource().load(write_timed(folder, {"Bundu Khan, hello.": spoken("user", -1.0, 2.0)}))
    turns = [e for e in call.events if isinstance(e, TurnEvent)]
    assert (turns[0].spoke_from_ms, turns[0].spoke_to_ms, turns[0].offset_ms) == (0, 3000, 3500)
    assert call.started_at.timestamp() == pytest.approx(T0 - 1, abs=0.001)


@pytest.mark.parametrize(
    "metrics",
    [
        {"started_speaking_at": "soon", "stopped_speaking_at": T0 + 2},
        {"started_speaking_at": T0 + 2, "stopped_speaking_at": T0 + 1},
        {"started_speaking_at": None, "stopped_speaking_at": None},
        {},
        "not metrics",
        {"started_speaking_at": float("nan"), "stopped_speaking_at": T0 + 2},
        {"started_speaking_at": float("-inf"), "stopped_speaking_at": T0 + 2},
        {"started_speaking_at": T0 + 1, "stopped_speaking_at": float("inf")},
        {"started_speaking_at": True, "stopped_speaking_at": T0 + 2},
    ],
)
def test_times_that_cannot_be_used_are_left_out(folder, metrics):
    # Changed test (reason): a start without an end is now kept (review: realtime models give only a start)
    call = RecordingSource().load(write_timed(folder, {"Bundu Khan, hello.": metrics}))
    first = call.events[0]
    assert (first.spoke_from_ms, first.spoke_to_ms) == (None, None)
    assert call.started_at.timestamp() == pytest.approx(T0, abs=0.001)


def test_a_record_without_times_is_unchanged(folder):
    call = RecordingSource().load(folder())
    assert all(getattr(e, "spoke_from_ms", None) is None for e in call.events)
    assert "spoke_from_ms" not in call.model_dump_json(exclude_none=True)


# Milestone 25 review.
def test_equal_start_and_stop_times_are_kept(folder):
    call = RecordingSource().load(write_timed(folder, {"Bundu Khan, hello.": spoken("user", 1.0, 1.0)}))
    assert (call.events[0].spoke_from_ms, call.events[0].spoke_to_ms) == (1000, 1000)


def test_a_start_without_an_end_is_kept(folder):
    """Realtime models give the caller's message only a start."""
    call = RecordingSource().load(write_timed(folder, {"Bundu Khan, hello.": {"started_speaking_at": T0 + 1.0}}))
    assert (call.events[0].spoke_from_ms, call.events[0].spoke_to_ms) == (1000, None)


@pytest.mark.parametrize("at", [1.0, T0 - 7200, T0 + 3 * 86400])
def test_a_time_off_the_calls_clock_is_left_out_and_listed(folder, at):
    call = RecordingSource().load(
        write_timed(folder, {"Bundu Khan, hello.": {"started_speaking_at": at, "stopped_speaking_at": at + 1}})
    )
    assert (call.events[0].spoke_from_ms, call.events[0].spoke_to_ms) == (None, None)
    assert call.started_at.timestamp() == pytest.approx(T0, abs=0.001)
    assert any("speaking time" in g for g in call.gaps)


def test_only_the_callers_and_the_agents_messages_carry_times(folder):
    call = RecordingSource().load(write_timed(folder, {"You are a customer.": spoken("system", -5.0, -4.0)}))
    assert call.started_at.timestamp() == pytest.approx(T0, abs=0.001)


def test_without_the_report_the_call_ends_after_the_last_speech(folder):
    path = write_timed(folder, {"It is 1,750.": spoken("user", 8.0, 20.0)})
    (path / "session_report.json").unlink()
    call = RecordingSource().load(path)
    assert call.ended_at.timestamp() >= T0 + 20 - 0.001
