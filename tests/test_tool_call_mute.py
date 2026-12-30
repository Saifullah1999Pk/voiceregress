"""Milestone 31: a Pipecat barge-in test replays the agent's tool runs, so a mute during tool calls is as it was."""

import copy
import json

import pytest

from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord, ToolCallEvent
from voiceregress.schema.cases import TestCase


# The record: when a tool ran
async def test_the_pipecat_recorder_notes_when_each_tool_ran(tmp_path):
    pytest.importorskip("pipecat")
    from test_pipecat_later_step import a_recorded_call

    call = await a_recorded_call(tmp_path)
    runs = [(e.name, e.ran_from_ms, e.ran_to_ms) for e in call.events if isinstance(e, ToolCallEvent)]
    assert runs and all(a is not None and b is not None for _, a, b in runs), runs
    assert all(0.4 <= (b - a) / 1000 <= 2.0 for _, a, b in runs), runs  # the tools sleep 0.5 s


def test_a_run_that_ends_before_it_starts_is_refused(call_data):
    call_data["events"][1].update(ran_from_ms=500, ran_to_ms=400)
    with pytest.raises(SchemaError, match="ran_to_ms"):
        parse(CallRecord, call_data)


def test_the_importer_gives_the_call_the_times_its_result_carries(tmp_path):
    from voiceregress.adapters.folder import RecordingSource

    folder = tmp_path / "call-1"
    folder.mkdir()
    (folder / "recording.json").write_text(
        json.dumps(
            {"recorder": "voiceregress 1", "framework": "pipecat", "call_id": "call-1", "agent_name": "a",
             "agent_inputs": {}, "started_at": 1000.0, "audio_started_at": None, "finished": True, "errors": []}
        ),
        encoding="utf-8",
    )  # fmt: skip
    items = [
        {"id": "item_1", "type": "message", "created_at": 1000.1, "role": "user", "content": ["Book Friday."]},
        {"id": "item_2", "type": "function_call", "created_at": 1000.2, "call_id": "c1", "name": "book",
         "arguments": "{}"},
        {"id": "item_3", "type": "function_call_output", "created_at": 1000.3, "call_id": "c1", "output": "ok",
         "is_error": False, "ran_started_at": 1000.25, "ran_finished_at": 1001.75},
        {"id": "item_4", "type": "function_call", "created_at": 1002.0, "call_id": "c2", "name": "book",
         "arguments": "{}"},
        {"id": "item_5", "type": "function_call_output", "created_at": 1002.1, "call_id": "c2", "output": "ok",
         "is_error": False, "ran_started_at": 1003.0, "ran_finished_at": 1002.5},
    ]  # fmt: skip
    (folder / "events.jsonl").write_text("\n".join(json.dumps(i) for i in items), encoding="utf-8")
    call = RecordingSource().load(folder)
    runs = [(e.ran_from_ms, e.ran_to_ms) for e in call.events if isinstance(e, ToolCallEvent)]
    assert runs == [(250, 1750), (None, None)]  # the second's end is before its start: left out


# The test
BARGE = {
    "schema_version": 1,
    "test_id": "b",
    "mode": "barge_in",
    "origin": {"call_id": "c", "rule": "heard", "event_seq": 2},
    "started_at": "2026-12-31T10:00:00+05:00",
    "clip": {"file": "clips/b.wav", "sha256": "ab" * 32, "sample_rate": 16000, "from_ms": 0, "to_ms": 2700},
    "agent_speech": [{"from_ms": 0, "to_ms": 300}],
    "caller_lines": ["One two."],
    "expect": [{"check": "heard", "pattern": "one"}],
}


def test_a_barge_in_test_takes_tool_runs_and_others_do_not():
    case = parse(TestCase, {**BARGE, "tool_runs": [{"from_ms": 0, "to_ms": 1200}, {"from_ms": 500, "to_ms": 900}]})
    assert [(r.from_ms, r.to_ms) for r in case.tool_runs] == [(0, 1200), (500, 900)]  # runs may overlap
    audio = {**copy.deepcopy(BARGE), "mode": "audio", "agent_speech": None, "tool_runs": [{"from_ms": 0, "to_ms": 1}]}
    with pytest.raises(SchemaError, match="tool_runs"):
        parse(TestCase, audio)


def test_a_draft_over_the_agent_holds_the_tool_runs_in_its_clip(call_data):
    from voiceregress.regression.draft import barge_in_window, draft_audio
    from voiceregress.schema.cases import AudioClip

    for event in call_data["events"]:
        if event["seq"] == 1:
            event["spoke_from_ms"], event["spoke_to_ms"] = 0, 1000
        if event["seq"] == 5:
            event["spoke_from_ms"], event["spoke_to_ms"] = 800, 1500
        if event["seq"] == 2:  # ran from before the clip to past its end
            event["ran_from_ms"], event["ran_to_ms"] = 600, 40000
        if event["seq"] == 6:  # ran after the clip
            event["ran_from_ms"], event["ran_to_ms"] = 5000, 6000
    call_data["source"]["framework"] = "pipecat"
    call = parse(CallRecord, call_data)
    start, end, _, _ = barge_in_window(call, 5)
    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=start, to_ms=end)
    case = draft_audio(call, 5, said="x", heard=None, number=1450, clip=clip, over_agent=True)
    assert [(r.from_ms, r.to_ms) for r in case.tool_runs] == [(600 - start, end + 30000 - start)]
