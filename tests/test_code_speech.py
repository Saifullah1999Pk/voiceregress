"""Milestone 33: speech of the agent's code that never enters the model's context (a filler said with
TTSSpeakFrame(..., append_to_context=False)) is the call's own, not part of the next reply."""

import json

import pytest

from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord, TurnEvent

ASK = {"role": "user", "content": "Book Friday."}


async def recorded(tmp_path, *speech, append=False):
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, TTSSpeakFrame
    from test_tool_call_mute import recorded_with_clock

    steps = [(1000.0, [ASK]), (1000.5, TTSSpeakFrame("One moment.", append_to_context=append))]
    for start, stop in speech:
        steps += [(start, BotStartedSpeakingFrame()), (stop, BotStoppedSpeakingFrame())]
    reply = {"role": "assistant", "content": "Booked for Friday."}
    filler = {"role": "assistant", "content": "One moment."}
    steps.append((1003.5, [ASK, filler, reply] if append else [ASK, reply]))
    return await recorded_with_clock(tmp_path, sorted(steps, key=lambda step: step[0]))


async def test_a_filler_outside_the_context_keeps_its_own_speech(tmp_path):
    call = await recorded(tmp_path, (1000.6, 1001.4), (1002.0, 1003.0))
    agent = [
        (e.text, e.spoke_from_ms, e.spoke_to_ms)
        for e in call.events
        if isinstance(e, TurnEvent) and e.speaker == "agent"
    ]
    assert agent == [("Booked for Friday.", 2000, 3000)]
    assert [(s.text, s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech] == [("One moment.", 600, 1400)]


async def test_a_filler_in_the_context_is_a_message_as_before(tmp_path):
    call = await recorded(tmp_path, (1000.6, 1001.4), (1002.0, 1003.0), append=True)
    assert call.code_speech == []


async def test_speech_that_began_before_the_filler_was_said_is_not_its(tmp_path):
    """The filler waits behind speech already under way: the next stretch is its."""
    call = await recorded(tmp_path, (1000.2, 1000.9), (1001.0, 1001.4), (1002.0, 1003.0))
    assert [(s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech] == [(1000, 1400)]


def test_code_speech_off_the_calls_clock_is_left_out_with_a_note(tmp_path):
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
        {"id": "item_2", "type": "code_speech", "created_at": 1000.2, "text": "Hold on.", "started_at": 1000.2,
         "stopped_at": 1000.9},
        {"id": "item_3", "type": "code_speech", "created_at": 1000.3, "text": "Far.", "started_at": 9.0e9,
         "stopped_at": 9.0e9},
    ]  # fmt: skip
    (folder / "events.jsonl").write_text("\n".join(json.dumps(i) for i in items), encoding="utf-8")
    call = RecordingSource().load(folder)
    assert [(s.text, s.spoke_from_ms, s.spoke_to_ms) for s in call.code_speech] == [("Hold on.", 200, 900)]
    assert any("code's speech" in gap for gap in call.gaps), call.gaps
    assert not any("could not be read" in gap for gap in call.gaps), call.gaps


def test_a_barge_in_draft_counts_the_codes_speech_as_the_agents(call_data):
    from voiceregress.regression.draft import barge_in_window

    for event in call_data["events"]:
        if event["seq"] == 5:
            event["spoke_from_ms"], event["spoke_to_ms"] = 800, 1500
    call_data["code_speech"] = [{"text": "One moment.", "spoke_from_ms": 600, "spoke_to_ms": 1000}]
    start, _, spans, _ = barge_in_window(parse(CallRecord, call_data), 5)
    assert (start, [(s.from_ms, s.to_ms) for s in spans]) == (300, [(300, 700)])


def test_a_greeting_the_code_said_is_the_agents_first_speech(call_data):
    from voiceregress.regression.draft import barge_in_window

    for event in call_data["events"]:
        if event["seq"] == 1:
            event["spoke_from_ms"], event["spoke_to_ms"] = 5000, 6000
        if event["seq"] == 5:
            event["spoke_from_ms"], event["spoke_to_ms"] = 5800, 6500
    call_data["code_speech"] = [{"text": "Hello, Smile Dental.", "spoke_from_ms": 100, "spoke_to_ms": 1500}]
    start, _, _, before = barge_in_window(parse(CallRecord, call_data), 5)
    assert before == start - 100
