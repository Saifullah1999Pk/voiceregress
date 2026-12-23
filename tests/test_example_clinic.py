"""The clinic example builds without a network: its replay target, its tools and its configuration."""

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("pipecat.services.google.llm")
CLINIC = Path(__file__).parent.parent / "examples" / "clinic"


@pytest.fixture
def clinic(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.syspath_prepend(str(CLINIC))
    import clinic_agent

    yield clinic_agent
    sys.modules.pop("clinic_agent", None)


def test_the_replay_target_builds_a_pipecat_agent_with_both_tools(clinic):
    from voiceregress.adapters.pipecat.transcript import ReplayAgent, TranscriptDriver

    agent = clinic.replay({}, datetime(2026, 12, 22, 10, tzinfo=UTC))
    assert isinstance(agent, ReplayAgent)
    assert "Tuesday 22 December 2026" in agent.context.get_messages()[0]["content"]
    case = {"check": "tool_not_called", "tool": "book_appointment"}
    from voiceregress.schema.base import parse
    from voiceregress.schema.cases import TestCase

    test = parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "t",
            "mode": "transcript",
            "origin": {"call_id": "c", "rule": "check-first", "event_seq": 3},
            "started_at": "2026-12-22T10:00:00Z",
            "caller_lines": ["Friday at 3."],
            "expect": [case],
        },
    )
    assert TranscriptDriver().blockers(test, clinic.replay) == []


async def test_its_tools_answer_like_a_clinic(clinic):
    answers = []

    class Params:
        arguments = {"day": "Friday"}

        async def result_callback(self, result):
            answers.append(result)

    await clinic.check_availability(Params())
    assert answers == [{"day": "friday", "free": ["10:00", "11:30", "16:00"]}]


def test_its_configuration_loads():
    from voiceregress.cli.config import load_config

    config = load_config(CLINIC / "voiceregress.yaml")
    assert config.driver == "pipecat" and [r.id for r in config.rules] == ["check-first", "argument_said"]


def test_its_committed_draft_still_fails_on_its_recorded_call():
    """Guards the example's failure (booked 16:00, a time the caller never said): a rule change once hid it."""
    from voiceregress.adapters.folder import RecordingSource
    from voiceregress.regression.approval import verify
    from voiceregress.store.files import load_case

    # Milestone 5; Milestone 7 after a note, on Pipecat and on LiveKit
    for name in ("call-20261222-140928", "call-20261223-105312", "clinic-livekit-20261223-131532"):
        call = RecordingSource().load(CLINIC / "recordings" / name)
        draft = load_case(CLINIC / "voice-tests" / f"{name}-6-argument-said-time.yaml")
        assert verify(call, draft)


def test_the_milestone_7_draft_answers_a_note_and_keeps_geminis_signatures():
    from voiceregress.store.files import load_case

    draft = load_case(CLINIC / "voice-tests" / "call-20261223-105312-6-argument-said-time.yaml")
    assert draft.already_done is not None and draft.already_done[-1].type == "note"
    assert any(getattr(s, "signature", None) for s in draft.already_done)


def test_the_livekit_clinic_builds_with_both_tools(monkeypatch):
    pytest.importorskip("livekit.plugins.google")
    from livekit.agents import llm

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.syspath_prepend(str(CLINIC))
    import clinic_livekit

    agent = clinic_livekit.replay({}, datetime(2026, 12, 23, 10, tzinfo=UTC))
    assert set(llm.ToolContext(agent.tools).function_tools) == {"check_availability", "book_appointment"}
    assert "Smile Dental Clinic" in str(agent.instructions)
    sys.modules.pop("clinic_livekit", None)
