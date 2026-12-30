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
from livekit.agents import AgentSession, APIConnectionError, APIConnectOptions, llm, stt, vad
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


def a_test(tmp_path, spans=((0, 400),), tail=0.3):
    (tmp_path / "clips").mkdir(exist_ok=True)
    tone = [0] * (RATE // 5) + [3000, -3000] * (RATE // 4) + [0] * round(RATE * tail)  # 0.2 s, 0.5 s tone, the tail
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


# Review of Milestone 26.
class LateSTT(ToneSTT):
    """Sends no interim words, and its final only some time after the speech, as Whisper through a StreamAdapter."""

    def __init__(self, delay=1.2, final=True):
        super().__init__()
        self.delay, self.final = delay, final

    def stream(self, *, language=None, conn_options=None):
        return LateStream(self, conn_options)


class LateStream(ToneStream):
    async def _run(self):
        speaking, later = False, []
        async for item in self._input_ch:
            if not isinstance(item, rtc.AudioFrame):
                continue
            loud = any(array("h", bytes(item.data)))
            if loud and not speaking:
                speaking = True
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH))
            elif not loud and speaking:
                speaking = False
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH))
                later.append(asyncio.ensure_future(self._final()))

    async def _final(self):
        await asyncio.sleep(self.owner.delay)
        if self.owner.final:
            self._event_ch.send_nowait(
                stt.SpeechEvent(
                    type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", "late words")]
                )
            )


# A session knows the caller is speaking from its voice detection, or, as here, from its recogniser's turns.
STT_TURNS = {"turn_detection": "stt"}
OVER_TONE = ((0, 900),)  # the agent speaks all through the caller's tone (0.2-0.7 s)


async def test_over_the_agents_first_speech_the_callers_words_are_dropped_as_on_a_call(tmp_path):
    """LiveKit drops the caller's audio while the agent's first speech warms its echo cancellation."""
    case = a_test(tmp_path, spans=OVER_TONE)
    seen = await SessionDriver({"b": tmp_path}, timeout=3).run(case, session_of(ToneSTT(), aec_warmup_duration=2.0))
    assert (seen.heard, seen.error) == ("", None)


async def test_after_the_agent_had_spoken_its_warm_up_is_over_and_the_words_are_kept(tmp_path):
    case = a_test(tmp_path, spans=OVER_TONE)
    warm = session_of(ToneSTT(), aec_warmup_duration=1.0)  # longer than the tone: all of it dropped without
    assert (await SessionDriver({"b": tmp_path}, timeout=3).run(case, warm)).heard == ""
    before = case.model_copy(update={"agent_first_spoke_before_ms": 60000})
    seen = await SessionDriver({"b": tmp_path}, timeout=3).run(before, session_of(ToneSTT(), aec_warmup_duration=1.0))
    assert (seen.heard, seen.error) == ("chicken tikka", None)


async def test_a_recogniser_with_no_interim_words_is_waited_for(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(
        a_test(tmp_path), session_of(LateSTT(delay=1.5), turn_handling=STT_TURNS)
    )
    assert (seen.heard, seen.error) == ("late words", None)


async def test_speech_that_never_gets_a_final_transcript_is_heard_as_nothing(tmp_path):
    """Changed test (reason): the re-review found that words dropped entirely under the agent (the mode's main case)
    give a session no transcript at all, as a recogniser that sends no final does; both are judged as heard nothing,
    a failure, not could-not-run. Interim words that never become final still could not run."""
    seen = await SessionDriver({"b": tmp_path}, timeout=6).run(
        a_test(tmp_path), session_of(LateSTT(final=False), turn_handling=STT_TURNS)
    )
    assert (seen.heard, seen.error) == ("", None)


async def test_the_session_can_cut_the_agents_silence(tmp_path):
    states = []
    case = a_test(tmp_path, spans=((0, 950),)).model_copy(update={"agent_first_spoke_before_ms": 60000})
    await SessionDriver({"b": tmp_path}, timeout=3).run(case, session_of(ToneSTT(), states, aec_warmup_duration=0.3))
    speaking = [t for t, s in states if s == "speaking"]
    stopped = [t for t, s in states if s == "listening" and speaking and t > speaking[-1]]
    assert speaking and stopped, states
    assert stopped[0] - speaking[-1] < 0.9, states  # cut before the 0.95 s of its silence had played


async def test_an_already_started_session_is_refused(tmp_path):
    session = session_of(ToneSTT())(None, None)
    session._started = True  # as after session.start(...)
    assert "already started" in SessionDriver({"b": tmp_path}).blockers(a_test(tmp_path), lambda i, s: session)[0]


async def test_a_session_that_cannot_be_built_at_run_time_names_the_session(tmp_path):
    seen = await SessionDriver({"b": tmp_path}).run(a_test(tmp_path), lambda i, s: 1 / 0)
    assert seen.error is not None and seen.error.startswith("the session:")


async def test_the_agents_silence_can_be_paused_as_a_room_output_can():
    """LiveKit resumes the agent after a false interruption only with an output that can pause."""
    from voiceregress.adapters.livekit.session import _Silent

    out, finished = _Silent(), []
    assert out.can_pause
    out.on("playback_finished", lambda ev: finished.append((round(time.monotonic() - start, 1), ev.interrupted)))
    start = time.monotonic()
    await out.capture_frame(rtc.AudioFrame(bytes(2 * 4800), 24000, 1, 4800))  # 0.2 s
    out.flush()
    await asyncio.sleep(0.05)
    out.pause()
    await asyncio.sleep(0.4)
    out.resume()
    await asyncio.sleep(0.4)
    assert finished and finished[0][1] is False and finished[0][0] >= 0.5, finished


async def test_the_agents_silence_stops_at_once_when_cut_and_says_so():
    from voiceregress.adapters.livekit.session import _Silent

    out, finished = _Silent(), []
    out.on("playback_finished", lambda ev: finished.append((round(time.monotonic() - start, 1), ev)))
    start = time.monotonic()
    await out.capture_frame(rtc.AudioFrame(bytes(2 * 24000), 24000, 1, 24000))  # 1 s
    out.flush()
    await asyncio.sleep(0.2)
    out.clear_buffer()
    await asyncio.sleep(0.1)
    assert finished, "no playback_finished after the cut"
    at, ev = finished[0]
    assert at <= 0.4 and ev.interrupted is True and 0.1 <= ev.playback_position <= 0.4


def test_the_listener_has_no_model_voice_or_tools_of_its_own():
    """A session's realtime model would otherwise be opened and sent the caller's clip."""
    from voiceregress.adapters.livekit.session import _Listener

    listener = _Listener()
    assert (listener.llm, listener.tts, listener.tools) == (None, None, [])
    assert listener._mcp_servers is None  # the session's servers and toolsets are not set up for it


async def test_the_agent_stops_speaking_when_its_span_ends(tmp_path):
    states = []
    case = a_test(tmp_path, spans=((1300, 1400),), tail=1.3)  # well after the caller's turn, so nothing cuts it
    await SessionDriver({"b": tmp_path}, timeout=5).run(case, session_of(ToneSTT(), states, aec_warmup_duration=None))
    speaking = [t for t, s in states if s == "speaking"]
    after = [t for t, s in states if s == "listening" and speaking and t > speaking[0]]
    assert speaking and after and after[0] - speaking[0] < 0.45, states  # 0.1 s of speech, not 1.4 s


class SlowStartStream(ToneStream):
    """Notices speech only 0.6 s after it began: after the clip's end, when the speech ends it."""

    async def _run(self):
        loud_at, later = None, []
        async for item in self._input_ch:
            if isinstance(item, rtc.AudioFrame) and any(array("h", bytes(item.data))) and loud_at is None:
                loud_at = time.monotonic()
                later.append(asyncio.ensure_future(self._late()))

    async def _late(self):
        await asyncio.sleep(0.6)
        self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH))
        await asyncio.sleep(0.2)
        self._event_ch.send_nowait(
            stt.SpeechEvent(
                type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", "at the end")]
            )
        )
        self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH))


class SlowStartSTT(ToneSTT):
    def stream(self, *, language=None, conn_options=None):
        return SlowStartStream(self, conn_options)


def end_tone_test(tmp_path):
    """Its tone runs to the clip's end (0.5 to 1.0 s)."""
    case = a_test(tmp_path)
    tone = [0] * (RATE // 2) + [3000, -3000] * (RATE // 4)
    with wave.open(str(tmp_path / "clips/b.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(RATE)
        out.writeframes(array("h", tone).tobytes())
    digest = hashlib.sha256((tmp_path / "clips/b.wav").read_bytes()).hexdigest()
    return case.model_copy(update={"clip": case.clip.model_copy(update={"sha256": digest})})


async def test_speech_noticed_only_after_the_clip_is_waited_for(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(
        end_tone_test(tmp_path), session_of(SlowStartSTT(), turn_handling=STT_TURNS)
    )
    assert (seen.heard, seen.error) == ("at the end", None)


class EmptyInterimStream(ToneStream):
    async def _run(self):
        async for item in self._input_ch:
            if isinstance(item, rtc.AudioFrame) and any(array("h", bytes(item.data))):
                self._event_ch.send_nowait(
                    stt.SpeechEvent(
                        type=stt.SpeechEventType.INTERIM_TRANSCRIPT, alternatives=[stt.SpeechData("en", "")]
                    )
                )


class EmptyInterimSTT(ToneSTT):
    def stream(self, *, language=None, conn_options=None):
        return EmptyInterimStream(self, conn_options)


async def test_an_empty_interim_is_not_words_still_to_come(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=2).run(a_test(tmp_path), session_of(EmptyInterimSTT()))
    assert (seen.heard, seen.error) == ("", None)  # heard nothing: a failure, not words never final


# Re-review of Milestone 26: with voice detection, as with Silero.
class LoudVAD(vad.VAD):
    """Speech where the clip is loud; it ends after 0.3 s of quiet."""

    def __init__(self):
        super().__init__(capabilities=vad.VADCapabilities(update_interval=0.02))

    def stream(self):
        return LoudVADStream(self)


class LoudVADStream(vad.VADStream):
    async def _main_task(self):
        speaking, quiet, speech, n = False, 0.0, 0.0, 0
        async for item in self._input_ch:
            if not isinstance(item, rtc.AudioFrame):
                continue
            n += item.samples_per_channel
            loud = any(array("h", bytes(item.data)))
            common = {"samples_index": n, "timestamp": time.time(), "frames": [item]}
            if loud:
                quiet, speech = 0.0, speech + item.duration
                if not speaking:
                    speaking = True
                    self._event_ch.send_nowait(
                        vad.VADEvent(
                            type=vad.VADEventType.START_OF_SPEECH,
                            speech_duration=speech,
                            silence_duration=0.0,
                            speaking=True,
                            **common,
                        )
                    )
            elif speaking:
                quiet += item.duration
                if quiet >= 0.3:
                    speaking = False
                    self._event_ch.send_nowait(
                        vad.VADEvent(
                            type=vad.VADEventType.END_OF_SPEECH,
                            speech_duration=speech,
                            silence_duration=quiet,
                            speaking=False,
                            **common,
                        )
                    )
                    speech = 0.0
            self._event_ch.send_nowait(
                vad.VADEvent(
                    type=vad.VADEventType.INFERENCE_DONE,
                    speech_duration=speech,
                    silence_duration=quiet,
                    probability=1.0 if loud else 0.0,
                    speaking=speaking,
                    **common,
                )
            )


async def timed_run(tmp_path, case, timeout=8, recogniser=None, **options):
    start = time.monotonic()
    build = session_of(recogniser or ToneSTT(), vad=LoudVAD(), **options)
    seen = await SessionDriver({"b": tmp_path}, timeout=timeout).run(case, build)
    return seen, time.monotonic() - start


async def test_words_dropped_entirely_under_the_warm_up_are_a_failure_found_soon(tmp_path):
    seen, took = await timed_run(tmp_path, a_test(tmp_path, spans=((0, 900),), tail=1.0), aec_warmup_duration=2.0)
    assert (seen.heard, seen.error) == ("", None)
    assert took < 7, took  # not the whole time limit


async def test_words_dropped_under_uninterruptible_speech_are_a_failure(tmp_path):
    case = a_test(tmp_path, spans=((0, 1500),), tail=1.0).model_copy(update={"agent_first_spoke_before_ms": 60000})
    seen, _ = await timed_run(
        tmp_path, case, aec_warmup_duration=0.3, turn_handling={"interruption": {"enabled": False}}
    )
    assert (seen.heard, seen.error) == ("", None)


async def test_finals_the_session_never_commits_are_still_heard(tmp_path):
    case = a_test(tmp_path, spans=((0, 1500),), tail=1.0).model_copy(update={"agent_first_spoke_before_ms": 60000})
    seen, _ = await timed_run(tmp_path, case, aec_warmup_duration=0.3, turn_handling={"interruption": {"min_words": 5}})
    assert (seen.heard, seen.error) == ("chicken tikka", None)


async def test_the_warm_up_left_is_what_the_call_had_left(tmp_path):
    """The warm-up runs from the agent's first speech: 1 s before the clip leaves 1 s of a 2 s one, over the tone."""
    case = a_test(tmp_path, spans=((0, 900),), tail=0.5)
    soon = case.model_copy(update={"agent_first_spoke_before_ms": 1000})
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(soon, session_of(ToneSTT(), aec_warmup_duration=2.0))
    assert (seen.heard, seen.error) == ("", None)  # the rest of the warm-up dropped the tone, as on the call
    later = case.model_copy(update={"agent_first_spoke_before_ms": 2500})
    seen = await SessionDriver({"b": tmp_path}, timeout=5).run(later, session_of(ToneSTT(), aec_warmup_duration=2.0))
    assert (seen.heard, seen.error) == ("chicken tikka", None)


def two_tones_test(tmp_path):
    """Two stretches of speech, 0.2-0.6 s and 1.2-1.6 s, with a pause the voice detection ends a segment at."""
    case = a_test(tmp_path)
    tone = (
        [0] * (RATE // 5)
        + [3000, -3000] * (RATE // 5)
        + [0] * (RATE * 3 // 5)
        + [3000, -3000] * (RATE // 5)
        + [0] * (RATE // 2)
    )
    with wave.open(str(tmp_path / "clips/b.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(RATE)
        out.writeframes(array("h", tone).tobytes())
    digest = hashlib.sha256((tmp_path / "clips/b.wav").read_bytes()).hexdigest()
    return case.model_copy(
        update={
            "clip": case.clip.model_copy(update={"sha256": digest}),
            "agent_speech": [case.agent_speech[0].model_copy(update={"from_ms": 2000, "to_ms": 2100})],
        }
    )


async def test_each_stretch_of_speech_is_waited_for_its_own_late_final(tmp_path):
    seen, _ = await timed_run(
        tmp_path, two_tones_test(tmp_path), recogniser=LateSTT(delay=2.0), aec_warmup_duration=None
    )
    assert (seen.heard, seen.error) == ("late words late words", None)


async def test_a_warm_up_cut_short_could_not_run(tmp_path):
    def build(i, s):
        session = session_of(ToneSTT(), aec_warmup_duration=1.0)(i, s)
        cut = []

        def interrupt(ev):
            if ev.new_state == "speaking" and not cut:
                cut.append(1)
                session.interrupt()

        session.on("agent_state_changed", interrupt)
        return session

    case = a_test(tmp_path).model_copy(update={"agent_first_spoke_before_ms": 60000})
    seen = await SessionDriver({"b": tmp_path}, timeout=3).run(case, build)
    assert seen.error is not None and "warm-up" in seen.error


async def test_an_error_from_elsewhere_names_the_session(tmp_path):
    from livekit.agents.voice.events import ErrorEvent

    class Broken(Exception):
        recoverable = False

    def build(i, s):
        session = session_of(ToneSTT())(i, s)
        asyncio.get_running_loop().call_later(
            0.3, lambda: session.emit("error", ErrorEvent(error=Broken("down"), source=None))
        )
        return session

    seen = await SessionDriver({"b": tmp_path}, timeout=3).run(a_test(tmp_path), build)
    assert seen.error is not None and seen.error.startswith("the session:")


class TwoFinalsStream(ToneStream):
    """Two finals for one stretch of speech, 0.3 s apart, a second after it ends (as a recogniser splitting a line)."""

    async def _run(self):
        speaking, later = False, []
        async for item in self._input_ch:
            if not isinstance(item, rtc.AudioFrame):
                continue
            loud = any(array("h", bytes(item.data)))
            if loud and not speaking:
                speaking = True
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH))
            elif not loud and speaking:
                speaking = False
                self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH))
                later.append(asyncio.ensure_future(self._finals()))

    async def _finals(self):
        for delay, words in ((1.0, "first"), (0.3, "second")):
            await asyncio.sleep(delay)
            self._event_ch.send_nowait(
                stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", words)])
            )


class TwoFinalsSTT(ToneSTT):
    def stream(self, *, language=None, conn_options=None):
        return TwoFinalsStream(self, conn_options)


async def test_a_second_final_soon_after_the_first_is_heard_too(tmp_path):
    seen = await SessionDriver({"b": tmp_path}, timeout=6).run(
        end_tone_test(tmp_path), session_of(TwoFinalsSTT(), turn_handling=STT_TURNS)
    )
    assert (seen.heard, seen.error) == ("first second", None)


async def test_a_late_final_ends_the_wait_for_it(tmp_path):
    case = a_test(tmp_path, spans=((0, 100),), tail=1.0)
    prompt, quick = await timed_run(tmp_path, case, aec_warmup_duration=None)
    late, slow = await timed_run(tmp_path, case, recogniser=LateSTT(delay=1.0), aec_warmup_duration=None)
    assert (prompt.heard, late.heard) == ("chicken tikka", "late words")
    assert slow < quick + 1.0, (quick, slow)  # done once it came, not 3 s after the caller stopped
    assert quick < 5.5, quick  # a final before the speech ended: no wait for a late one (4.5 s measured; +3 s if so)


async def test_an_agent_that_never_starts_speaking_could_not_run_saying_so(tmp_path):
    def build(i, s):
        session = session_of(ToneSTT(), aec_warmup_duration=1.0)(i, s)
        session.say = lambda *a, **k: _NeverSpeaks()  # the agent's speech never plays
        return session

    class _NeverSpeaks:
        interrupted = False

        async def wait_for_playout(self):
            return None

    case = a_test(tmp_path).model_copy(update={"agent_first_spoke_before_ms": 60000})
    seen = await SessionDriver({"b": tmp_path}, timeout=1).run(case, build)
    assert seen.error is not None and "did not start speaking" in seen.error
