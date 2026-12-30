"""Milestone 26: a barge_in test plays the caller's audio into the agent's own session while the agent speaks at its
recorded times, and judges what the session heard (ADR-12)."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from voiceregress.evaluation.checks import judge
from voiceregress.regression.approval import ApprovalError, approve, is_approved, verify
from voiceregress.regression.run import run_case
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
CLIP = {"file": "clips/b.wav", "sha256": "ab" * 32, "sample_rate": 16000, "from_ms": 0, "to_ms": 990}
BARGE: dict[str, Any] = {
    "schema_version": 1,
    "test_id": "b",
    "mode": "barge_in",
    "origin": {"call_id": "call-1", "rule": "heard", "event_seq": 5},
    "started_at": "2026-12-18T15:44:24+05:00",
    "clip": CLIP,
    "agent_speech": [{"from_ms": 0, "to_ms": 400}],
    "caller_lines": ["It's 1,450 rupees."],
    "expect": [{"check": "heard_number", "number": 1450}],
}


def barge(**changes: Any) -> TestCase:
    return parse(TestCase, {**json.loads(json.dumps(BARGE)), **changes})


# The schema


def test_a_barge_in_case_survives_a_save_and_reload():
    case = barge()
    assert parse(TestCase, json.loads(case.model_dump_json())) == case
    assert case.agent_speech is not None and case.agent_speech[0].to_ms == 400


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"clip": None}, "needs a clip"),
        ({"agent_speech": None}, "agent_speech"),
        ({"agent_speech": []}, "agent_speech"),
        ({"agent_speech": [{"from_ms": 400, "to_ms": 400}]}, "before"),
        ({"agent_speech": [{"from_ms": -1, "to_ms": 400}]}, "from_ms"),
        ({"expect": [{"check": "not_said", "pattern": "as an ai"}]}, "not_said"),
        ({"caller_lines": ["One.", "Two."]}, "one caller line"),
        ({"already_done": [{"type": "note", "role": "developer", "text": "x"}]}, "already_done"),
    ],
)
def test_a_bad_barge_in_case_is_refused(change, message):
    data = {**json.loads(json.dumps(BARGE)), **change}
    data = {k: v for k, v in data.items() if v is not None}
    with pytest.raises(SchemaError, match=message):
        parse(TestCase, data)


def test_only_a_barge_in_test_takes_agent_speech():
    audio = {**BARGE, "mode": "audio"}
    with pytest.raises(SchemaError, match="agent_speech"):
        parse(TestCase, audio)


# Judging, approval, running


def test_what_the_session_heard_is_judged_as_an_audio_test():
    assert judge(barge(), Observation(heard="It's 1,450 rupees.")) == []
    assert judge(barge(), Observation(heard="It's for 50 rupees.")) == [
        'heard "It\'s for 50 rupees.", which does not hold the number 1450'
    ]
    assert judge(barge(), Observation(heard="")) == ["the recogniser heard nothing"]


@pytest.fixture
def call(call_data):
    return parse(CallRecord, call_data)


def test_verify_judges_the_line_as_the_call_heard_it(call):
    assert verify(call, barge()) == ["heard 'It’s 1,750 rupees.', which does not hold the number 1450"]
    with pytest.raises(ApprovalError, match="caller line"):
        verify(call, barge(origin={"call_id": "call-1", "rule": "heard", "event_seq": 6}))


def test_approval_needs_someone_who_listened(call):
    with pytest.raises(ApprovalError, match="listen"):
        approve(call, barge(), "Saif", NOW)
    approved = approve(call, barge(), "Saif", NOW, listened=True)
    assert is_approved(approved)
    unheard = approved.model_copy(update={"approval": approved.approval.model_copy(update={"listened": None})})
    assert not is_approved(unheard)


async def test_they_run_one_at_a_time(call):
    class Slow:
        mode, open, most = "barge_in", 0, 0

        def blockers(self, case, target):
            return []

        async def run(self, case, target):
            Slow.open += 1
            Slow.most = max(Slow.most, Slow.open)
            await asyncio.sleep(0.02)
            Slow.open -= 1
            return Observation(heard="It's 1,450 rupees.")

    async def no_wait(_seconds):
        return None

    approved = approve(call, barge(), "Saif", NOW, listened=True)
    result = await run_case(approved, Slow(), target=None, repeat=3, sleep=no_wait)
    assert (Slow.most, result.passed) == (1, 3)


# Drafting


def timed(call_data, times):
    """``times``: event seq -> (spoke_from_ms, spoke_to_ms)."""
    for event in call_data["events"]:
        if event["seq"] in times:
            event["spoke_from_ms"], event["spoke_to_ms"] = times[event["seq"]]
    return parse(CallRecord, call_data)


def test_the_window_runs_from_the_agents_overlapping_turn_to_the_end_of_the_line(call_data):
    from voiceregress.regression.draft import barge_in_window

    call = timed(call_data, {1: (12610, 15480), 5: (14790, 19630)})  # the scripted call's first barge-in
    start, end, spans, _ = barge_in_window(call, 5)
    assert (start, end) == (12310, 20130)
    assert [(s.from_ms, s.to_ms) for s in spans] == [(300, 3170)]


def test_the_agents_turns_after_the_line_are_not_in_the_window(call_data):
    from voiceregress.regression.draft import barge_in_window

    call_data["events"].append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 2200,
            "speaker": "agent",
            "text": "Later.",
            "spoke_from_ms": 2200,
            "spoke_to_ms": 2600,
        }
    )
    call = timed(call_data, {1: (0, 1000), 5: (800, 1500)})
    start, end, spans, _ = barge_in_window(call, 5)
    assert (start, end) == (0, 2000)  # not before the call's start
    assert [(s.from_ms, s.to_ms) for s in spans] == [(0, 1000)]


def test_a_draft_over_the_agent(call_data):
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    call = timed(call_data, {1: (0, 1000), 5: (800, 1500)})
    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=0, to_ms=2000)
    case = draft_audio(call, 5, said="It's 1,450 rupees.", heard=None, number=1450, clip=clip, over_agent=True)
    assert (case.mode, case.test_id, case.caller_lines) == ("barge_in", "call-1-5-over-agent", ["It's 1,450 rupees."])
    assert [(s.from_ms, s.to_ms) for s in case.agent_speech] == [(0, 1000)]
    assert verify(call, case)  # the call heard 1,750


@pytest.mark.parametrize(
    ("times", "message"),
    [
        ({1: (0, 1000)}, "speaking times"),  # the line has none
        ({5: (800, 1500)}, "was not speaking"),  # the agent's turn has none
        ({1: (0, 700), 5: (800, 1500)}, "was not speaking"),  # it had stopped
    ],
)
def test_a_draft_over_the_agent_needs_them_to_overlap(call_data, times, message):
    from voiceregress.regression.draft import DraftError, barge_in_window

    with pytest.raises(DraftError, match=message):
        barge_in_window(timed(call_data, times), 5)


# Review of Milestone 26.


def test_spans_must_be_in_order_and_apart():
    with pytest.raises(SchemaError, match="overlap"):
        barge(agent_speech=[{"from_ms": 0, "to_ms": 400}, {"from_ms": 300, "to_ms": 600}])
    with pytest.raises(SchemaError, match="overlap"):
        barge(agent_speech=[{"from_ms": 500, "to_ms": 600}, {"from_ms": 0, "to_ms": 400}])
    assert len(barge(agent_speech=[{"from_ms": 0, "to_ms": 400}, {"from_ms": 400, "to_ms": 600}]).agent_speech) == 2


def test_how_long_the_agent_had_spoken_before_is_kept_and_only_in_a_barge_in_test():
    assert barge(agent_first_spoke_before_ms=1200).agent_first_spoke_before_ms == 1200
    with pytest.raises(SchemaError, match="agent_first_spoke_before_ms"):
        barge(agent_first_spoke_before_ms=-1)
    with pytest.raises(SchemaError, match="agent_first_spoke_before_ms"):
        parse(
            TestCase,
            {
                k: v
                for k, v in {**BARGE, "mode": "audio", "agent_first_spoke_before_ms": 5}.items()
                if k != "agent_speech"
            },
        )


def test_messages_name_the_mode_with_the_right_article():
    with pytest.raises(SchemaError, match="a barge_in test holds one caller line"):
        barge(caller_lines=["One.", "Two."])
    with pytest.raises(SchemaError, match="does not belong in a barge_in test"):
        barge(expect=[{"check": "not_said", "pattern": "as an ai"}])


def test_the_window_holds_the_agents_speech_in_its_lead_and_tail(call_data):
    from voiceregress.regression.draft import barge_in_window

    call_data["events"].append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 1600,
            "speaker": "agent",
            "text": "So.",
            "spoke_from_ms": 1700,
            "spoke_to_ms": 1800,
        }
    )  # after the line, inside the tail
    call = timed(call_data, {1: (100, 1100), 5: (1000, 1500)})
    start, end, spans, before = barge_in_window(call, 5)
    assert (start, end, before) == (0, 2000, None)  # its first speech is in the clip
    assert [(s.from_ms, s.to_ms) for s in spans] == [(100, 1100), (1700, 1800)]


def test_a_window_after_the_agents_earlier_turns_says_it_spoke_before(call_data):
    from voiceregress.regression.draft import barge_in_window

    call_data["events"].append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 3000,
            "speaker": "agent",
            "text": "Total?",
            "spoke_from_ms": 3000,
            "spoke_to_ms": 4000,
        }
    )
    call_data["events"].append(
        {
            "type": "turn",
            "seq": 11,
            "offset_ms": 4500,
            "speaker": "caller",
            "text": "It is 1,450.",
            "spoke_from_ms": 3500,
            "spoke_to_ms": 4400,
        }
    )
    call = timed(call_data, {1: (0, 1000)})
    start, end, spans, before = barge_in_window(call, 11)
    assert (start, end, before) == (2700, 4900, 2700)  # the agent first spoke at the call's start, 2.7 s before
    assert [(s.from_ms, s.to_ms) for s in spans] == [(300, 1300)]


def test_an_agent_turn_of_no_length_is_left_out(call_data):
    from voiceregress.regression.draft import DraftError, barge_in_window

    with pytest.raises(DraftError, match="was not speaking"):
        barge_in_window(timed(call_data, {1: (900, 900), 5: (800, 1500)}), 5)


def test_a_draft_says_whether_the_agent_spoke_before(call_data):
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    call = timed(call_data, {1: (0, 1000), 5: (800, 1500)})
    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=0, to_ms=2000)
    case = draft_audio(call, 5, said="It's 1,450 rupees.", heard=None, number=1450, clip=clip, over_agent=True)
    assert (
        case.agent_first_spoke_before_ms is None
    )  # the call's first agent speech: LiveKit's warm-up applied on the call


def test_an_earlier_agent_turn_without_times_counts_as_long_enough_to_end_the_warm_up(call_data):
    from voiceregress.regression.draft import UNTIMED_SPEECH_MS, barge_in_window

    call_data["events"].append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 3000,
            "speaker": "agent",
            "text": "Total?",
            "spoke_from_ms": 3000,
            "spoke_to_ms": 4000,
        }
    )
    call_data["events"].append(
        {
            "type": "turn",
            "seq": 11,
            "offset_ms": 4500,
            "speaker": "caller",
            "text": "It is 1,450.",
            "spoke_from_ms": 3500,
            "spoke_to_ms": 4400,
        }
    )
    _, _, _, before = barge_in_window(parse(CallRecord, call_data), 11)  # the agent's first turn has no times
    assert before == UNTIMED_SPEECH_MS


def test_overlapping_recorded_agent_turns_become_one_span(call_data):
    from voiceregress.regression.draft import barge_in_window

    call_data["events"].insert(
        1,
        {
            "type": "turn",
            "seq": 0,
            "offset_ms": 0,
            "speaker": "agent",
            "text": "Also.",
            "spoke_from_ms": 600,
            "spoke_to_ms": 1200,
        },
    )
    for i, e in enumerate(call_data["events"]):
        e["seq"] = i + 1
    call = timed(call_data, {1: (0, 1000), 6: (800, 1500)})  # line 5 is now event 6
    _, _, spans, _ = barge_in_window(call, 6)
    assert [(s.from_ms, s.to_ms) for s in spans] == [(0, 1200)]


def test_the_warm_up_clock_runs_from_the_agents_first_speech_however_short(call_data):
    """LiveKit's warm-up is a clock started at the agent's first speech: a short greeting long ago used all of it."""
    from voiceregress.regression.draft import barge_in_window

    call_data["events"].append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 9000,
            "speaker": "agent",
            "text": "Total?",
            "spoke_from_ms": 9000,
            "spoke_to_ms": 10000,
        }
    )
    call_data["events"].append(
        {
            "type": "turn",
            "seq": 11,
            "offset_ms": 10500,
            "speaker": "caller",
            "text": "It is 1,450.",
            "spoke_from_ms": 9500,
            "spoke_to_ms": 10400,
        }
    )
    call = timed(call_data, {1: (1000, 1300)})  # a 0.3 s greeting at 1 s
    _, _, _, before = barge_in_window(call, 11)
    assert before == 8700 - 1000  # from the greeting's start to the clip's (8.7 s)


def test_a_barge_in_draft_from_a_pipecat_call(call_data):
    """Milestone 29: Pipecat recordings have speaking times since 0.18, and its replay goes through the aggregator."""
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    call_data["source"]["framework"] = "pipecat"
    call = timed(call_data, {1: (0, 1000), 5: (800, 1500)})
    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=0, to_ms=2000)
    case = draft_audio(call, 5, said="x", heard=None, number=1450, clip=clip, over_agent=True)
    assert case.mode == "barge_in" and [(s.from_ms, s.to_ms) for s in case.agent_speech] == [(0, 1000)]


def test_a_line_without_speaking_times_says_which_recordings_have_them(call_data):
    from voiceregress.regression.draft import DraftError, barge_in_window

    with pytest.raises(
        DraftError, match=r"LiveKit recording imported by voiceregress 0\.16.*Pipecat recording made by"
    ):
        barge_in_window(timed(call_data, {1: (0, 1000)}), 5)


# Review of Milestone 29.
def test_the_agents_speech_past_the_clips_end_keeps_its_length(call_data):
    """A mute while the agent speaks lasts until it stops: words the recogniser gives after the clip are muted then."""
    from voiceregress.regression.draft import barge_in_window

    call = timed(call_data, {1: (100, 3000), 5: (1000, 1500)})
    start, end, spans, _ = barge_in_window(call, 5)
    assert (start, end) == (0, 2000)
    assert [(s.from_ms, s.to_ms) for s in spans] == [(100, 3000)]


def test_a_pipecat_barge_in_test_verifies_against_the_call(call_data):
    from voiceregress.regression.draft import draft_audio
    from voiceregress.schema.cases import AudioClip

    call_data["source"]["framework"] = "pipecat"
    call = timed(call_data, {1: (0, 1000), 5: (800, 1500)})
    clip = AudioClip(file="clips/x.wav", sha256="ab" * 32, sample_rate=16000, from_ms=0, to_ms=2000)
    case = draft_audio(call, 5, said="It's 1,450 rupees.", heard=None, number=1450, clip=clip, over_agent=True)
    assert verify(call, case)  # the call heard 1,750


def test_the_agents_speech_past_the_clip_is_cut_well_before_the_time_limit(call_data):
    """A turn that ran on for minutes would hold the run past the time limit: 30 s past the clip is enough."""
    from voiceregress.regression.draft import barge_in_window

    call = timed(call_data, {1: (100, 200000), 5: (1000, 1500)})
    _, end, spans, _ = barge_in_window(call, 5)
    assert [(s.from_ms, s.to_ms) for s in spans] == [(100, end + 30000)]
