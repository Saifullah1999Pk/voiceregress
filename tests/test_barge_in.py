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
