"""Milestone 26: the LiveKit session driver plays a barge-in test's clip into the agent's own session while the agent
speaks at its recorded times, and reports what the session heard. LiveKit's real AgentSession, a fake recogniser."""

import asyncio
import hashlib
import time
import wave
from array import array

import pytest

pytest.importorskip("livekit.agents")
from livekit import rtc
from livekit.agents import AgentSession, APIConnectionError, APIConnectOptions, llm, stt
from livekit.agents.voice.agent_session import SessionConnectOptions

from voiceregress.adapters.livekit.session import SessionDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase

RATE = 16000


class ToneStream(stt.RecognizeStream):
    """Hears the clip's tone: words once it is over, or interim words that never become final."""

    def __init__(self, owner, conn_options):
        super().__init__(stt=owner, conn_options=conn_options, sample_rate=RATE)
        self.owner = owner

    async def _run(self):
        speaking = False
        async for item in self._input_ch:
            if not isinstance(item, rtc.AudioFrame):
                continue
            loud = any(array("h", bytes(item.data)))
            if loud and not speaking:
                speaking = True
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH))
                if self.owner.fail:
                    raise APIConnectionError("gateway gone")
            elif not loud and speaking:
                speaking = False
                kind = (
                    stt.SpeechEventType.INTERIM_TRANSCRIPT if self.owner.stuck else stt.SpeechEventType.FINAL_TRANSCRIPT
                )
                self._event_ch.send_nowait(
                    stt.SpeechEvent(type=kind, alternatives=[stt.SpeechData("en", self.owner.words)])
                )
                if not self.owner.stuck:
                    self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH))


class ToneSTT(stt.STT):
    def __init__(self, words="chicken tikka", fail=False, stuck=False):
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=True))
        self.words, self.fail, self.stuck = words, fail, stuck

    @property
    def model(self):
        return "fake-stt"

    async def _recognize_impl(self, buffer, *, language=None, conn_options=None):
        raise NotImplementedError

    def stream(self, *, language=None, conn_options=None):
        return ToneStream(self, conn_options)


class CountingLLM(llm.LLM):
    """Counts how often the session asks it for a reply: never, in a barge-in replay."""

    asked = 0

    def chat(self, **_kwargs):
        CountingLLM.asked += 1
        raise RuntimeError("the agent's model must not be called")


def a_test(tmp_path, spans=((0, 400),)):
    (tmp_path / "clips").mkdir(exist_ok=True)
    tone = [0] * (RATE // 5) + [3000, -3000] * (RATE // 4) + [0] * (RATE * 3 // 10)  # 0.2 s, 0.5 s tone, 0.3 s
    with wave.open(str(tmp_path / "clips/b.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(RATE)
        out.writeframes(array("h", tone).tobytes())
    digest = hashlib.sha256((tmp_path / "clips/b.wav").read_bytes()).hexdigest()
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "b",
            "mode": "barge_in",
            "origin": {"call_id": "c", "rule": "heard", "event_seq": 2},
            "started_at": "2026-12-30T10:00:00+05:00",
            "clip": {"file": "clips/b.wav", "sha256": digest, "sample_rate": RATE, "from_ms": 0, "to_ms": 1000},
            "agent_speech": [{"from_ms": a, "to_ms": b} for a, b in spans],
            "caller_lines": ["Chicken tikka."],
            "expect": [{"check": "heard", "pattern": "tikka"}],
        },
    )


def session_of(recogniser, seen=None, **options):
    def build(agent_inputs, started_at):
        session = AgentSession(
            stt=recogniser,
            conn_options=SessionConnectOptions(stt_conn_options=APIConnectOptions(max_retry=0)),
            **options,
        )
        if seen is not None:
            start = time.monotonic()
            session.on(
                "agent_state_changed", lambda ev: seen.append((round(time.monotonic() - start, 2), ev.new_state))
            )
        return session

    return build


async def test_what_the_session_heard_comes_back(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(a_test(tmp_path), session_of(ToneSTT()))
    assert (seen.heard, seen.error, seen.model) == ("chicken tikka", None, "fake-stt")


async def test_the_agent_speaks_at_its_recorded_time(tmp_path):
    states = []
    case = a_test(tmp_path, spans=((300, 700),))
    await SessionDriver({"b": tmp_path}, timeout=5).run(case, session_of(ToneSTT(), states))
    speaking = [t for t, state in states if state == "speaking"]
    assert speaking and 0.2 <= speaking[0] <= 0.8, states


async def test_the_agents_model_is_never_called(tmp_path):
    CountingLLM.asked = 0
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(
        a_test(tmp_path), session_of(ToneSTT(), llm=CountingLLM())
    )
    assert seen.heard == "chicken tikka" and CountingLLM.asked == 0


async def test_a_recogniser_that_fails_could_not_run(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(a_test(tmp_path), session_of(ToneSTT(fail=True)))
    assert seen.error is not None and "the recogniser" in seen.error


async def test_words_that_never_become_final_could_not_run(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=1.5).run(a_test(tmp_path), session_of(ToneSTT(stuck=True)))
    assert seen.error is not None and "no final transcript" in seen.error


async def test_what_would_make_the_replay_meaningless_is_found_first(tmp_path):
    """Async: an AgentSession is built in an event loop, as run_case calls blockers inside its own."""
    case = a_test(tmp_path)
    driver = SessionDriver({"b": tmp_path})
    assert driver.blockers(case, session_of(ToneSTT())) == []
    assert "not a LiveKit AgentSession" in driver.blockers(case, lambda i, s: object())[0]
    assert "could not be built" in driver.blockers(case, lambda i, s: 1 / 0)[0]
    assert "no recogniser" in driver.blockers(case, lambda i, s: AgentSession())[0]
    (tmp_path / "clips/b.wav").write_bytes(b"changed")
    assert "changed" in driver.blockers(case, session_of(ToneSTT()))[0]
    (tmp_path / "clips/b.wav").unlink()
    assert "no clip" in driver.blockers(case, session_of(ToneSTT()))[0]


async def test_the_session_is_closed_however_the_run_ends(tmp_path):
    made = []

    def build(i, s):
        session = session_of(ToneSTT(fail=True))(i, s)
        made.append(session)
        return session

    await SessionDriver({"b": tmp_path}, timeout=5).run(a_test(tmp_path), build)
    await asyncio.sleep(0)
    assert made and made[0]._started is False  # closed
