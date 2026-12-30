"""Milestone 29: the Pipecat session driver plays a barge-in test's clip through the agent's own recogniser and user
aggregator while the agent speaks at its recorded times, and reports the caller's words that reached the conversation.
Pipecat's real user aggregator, its real mute strategies; a recogniser and a voice detector faked."""

import asyncio
import hashlib
import time
import wave
from array import array

import pytest

pytest.importorskip("pipecat")
from pipecat.audio.vad.vad_analyzer import VADAnalyzer, VADParams
from pipecat.frames.frames import (
    BotSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InputAudioRawFrame,
    TranscriptionFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair, LLMUserAggregatorParams
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.stt_service import STTService
from pipecat.turns.user_mute import AlwaysUserMuteStrategy, MuteUntilFirstBotCompleteUserMuteStrategy
from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from voiceregress.adapters.pipecat.session import SessionDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase

RATE = 16000
WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


class LoudVAD(VADAnalyzer):
    """Hears any sound as speech: the clip's tone."""

    def __init__(self):
        super().__init__(params=VADParams(start_secs=0.06, stop_secs=0.2, min_volume=0.0))

    def num_frames_required(self) -> int:
        return (self.sample_rate or RATE) // 50

    def voice_confidence(self, buffer: bytes) -> float:
        return 1.0 if any(array("h", buffer)) else 0.0


class WordsSTT(STTService):
    """Streams a final word for each 200 ms of sound, as the caller says it: a mute shows in the words it drops."""

    def __init__(self, fail=False, **kwargs):
        super().__init__(**kwargs)
        self.loud, self.fail = 0, fail

    async def run_stt(self, audio: bytes):
        yield None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame) and any(array("h", frame.audio)):
            self.loud += 1
            if self.fail and self.loud == 5:
                await self.push_error("the recogniser's key was refused")
            if self.loud % 10 == 0 and self.loud // 10 <= len(WORDS):
                await self.push_frame(TranscriptionFrame(WORDS[self.loud // 10 - 1], "caller", "now"))


class Spy(FrameProcessor):
    """Notes the agent's speaking frames and the clip's sound reaching the processors, with their times."""

    def __init__(self, seen):
        super().__init__()
        self.seen, self.t0 = seen, time.monotonic()

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        kind = type(frame).__name__
        if isinstance(frame, BotStartedSpeakingFrame | BotStoppedSpeakingFrame | BotSpeakingFrame):
            self.seen.append((round(time.monotonic() - self.t0, 2), kind, direction))
        elif isinstance(frame, InputAudioRawFrame) and any(array("h", frame.audio)) and "loud" not in self.seen:
            self.seen.append("loud")
        await self.push_frame(frame, direction)


def a_test(tmp_path, spans=((0, 400),), before=None):
    """0.3 s of silence, 2 s of sound (the ten words, one every 200 ms), 0.4 s of silence."""
    (tmp_path / "clips").mkdir(exist_ok=True)
    tone = [0] * round(RATE * 0.3) + [3000, -3000] * RATE + [0] * round(RATE * 0.4)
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
            "clip": {"file": "clips/b.wav", "sha256": digest, "sample_rate": RATE, "from_ms": 0, "to_ms": 2700},
            "agent_speech": [{"from_ms": a, "to_ms": b} for a, b in spans],
            "agent_first_spoke_before_ms": before,
            "caller_lines": ["One two three four five six seven eight nine ten."],
            "expect": [{"check": "heard", "pattern": "one"}],
        },
    )


def session_of(mutes=(), stt=None, seen=None, speech_timeout=0.2, stop_timeout=5.0, start=VADUserTurnStartStrategy):
    """The call's processors from the recogniser to the user aggregator, built new on each call."""

    def build(agent_inputs, started_at):
        turns = UserTurnStrategies(
            start=[start()],
            stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=speech_timeout)],
        )
        params = LLMUserAggregatorParams(
            user_turn_strategies=turns,
            user_mute_strategies=[mute() for mute in mutes],
            vad_analyzer=LoudVAD(),
            user_turn_stop_timeout=stop_timeout,
        )
        pair = LLMContextAggregatorPair(LLMContext(), user_params=params)
        spy = [Spy(seen)] if seen is not None else []
        return [stt or WordsSTT(), *spy, pair.user()]

    return build


async def run(tmp_path, case, target, timeout=10):
    return await SessionDriver({"b": tmp_path}, timeout=timeout).run(case, target)


async def test_the_callers_words_that_reached_the_conversation_come_back(tmp_path):
    seen = await run(tmp_path, a_test(tmp_path), session_of())
    assert (seen.heard, seen.error) == (" ".join(WORDS), None)


async def test_a_mute_while_the_agent_speaks_loses_the_words_said_over_it(tmp_path):
    """The agent speaks for the clip's first 1.2 s: the caller's first words (at 0.5 to 0.9 s) are lost."""
    seen = await run(tmp_path, a_test(tmp_path, spans=((0, 1200),)), session_of(mutes=[AlwaysUserMuteStrategy]))
    assert seen.error is None
    words = seen.heard.split()
    assert not {"one", "two", "three"} & set(words) and words[-3:] == ["eight", "nine", "ten"], seen.heard


async def test_words_all_said_over_a_muting_agent_are_heard_as_nothing(tmp_path):
    seen = await run(tmp_path, a_test(tmp_path, spans=((0, 2700),)), session_of(mutes=[AlwaysUserMuteStrategy]))
    assert (seen.heard, seen.error) == ("", None)  # a failure, not an error


async def test_a_mute_until_the_agents_first_speech_ends_counts_speech_before_the_clip(tmp_path):
    """The agent first spoke in the clip (1.2 to 1.4 s): muted until then. It had spoken before: nothing muted."""
    mutes = [MuteUntilFirstBotCompleteUserMuteStrategy]
    first = await run(tmp_path, a_test(tmp_path, spans=((1200, 1400),)), session_of(mutes=mutes))
    assert first.error is None and not {"one", "two", "three", "four"} & set(first.heard.split()), first.heard
    later = await run(tmp_path, a_test(tmp_path, spans=((1200, 1400),), before=60000), session_of(mutes=mutes))
    assert (later.heard, later.error) == (" ".join(WORDS), None)


async def test_the_agent_speaks_at_its_recorded_times_both_ways(tmp_path):
    seen = []
    await run(tmp_path, a_test(tmp_path, spans=((300, 900),)), session_of(seen=seen))
    up = [(t, kind) for t, kind, way in (s for s in seen if s != "loud") if way == FrameDirection.UPSTREAM]
    started = [t for t, kind in up if kind == "BotStartedSpeakingFrame"]
    stopped = [t for t, kind in up if kind == "BotStoppedSpeakingFrame"]
    speaking = [t for t, kind in up if kind == "BotSpeakingFrame"]
    assert len(started) == len(stopped) == 1, seen
    assert 0.4 <= stopped[0] - started[0] <= 0.8, seen
    assert len(speaking) >= 2 and all(started[0] <= t <= stopped[0] for t in speaking), seen
    # the spy is before the aggregator, where the agent's frames come up from the output transport on a call
    assert all(way == FrameDirection.UPSTREAM for *_, way in (s for s in seen if s != "loud")), seen


async def test_the_agent_speaks_a_moment_before_the_clip_when_it_had_spoken_before(tmp_path):
    seen = []
    await run(tmp_path, a_test(tmp_path, spans=((1500, 1700),), before=5000), session_of(seen=seen))
    first_sound = seen.index("loud")
    early = [s for s in seen[:first_sound] if s[1] == "BotStoppedSpeakingFrame"]
    assert early, seen


async def test_the_agent_says_nothing_before_the_clip_when_it_had_not_spoken(tmp_path):
    seen = []
    await run(tmp_path, a_test(tmp_path, spans=((1500, 1700),)), session_of(seen=seen))
    assert "loud" in seen and not any(s != "loud" for s in seen[: seen.index("loud")]), seen


async def test_a_recogniser_error_is_an_error(tmp_path):
    seen = await run(tmp_path, a_test(tmp_path), session_of(stt=WordsSTT(fail=True)))
    assert seen.error and "key was refused" in seen.error


async def test_a_turn_still_open_at_the_time_limit_is_an_error(tmp_path):
    # past the wait for a slow recogniser's words (3 s): only the open turn keeps the run going
    seen = await run(tmp_path, a_test(tmp_path), session_of(speech_timeout=30, stop_timeout=60), timeout=4)
    assert seen.error and "turn" in seen.error and "4 s" in seen.error


@pytest.mark.parametrize(
    ("returns", "says"),
    [
        (lambda: "a session", "a list"),
        (lambda: [], "recogniser"),
        (lambda: [WordsSTT()], "user aggregator"),
        (lambda: [LLMContextAggregatorPair(LLMContext()).user(), WordsSTT()], "user aggregator"),
    ],
)
def test_a_session_target_that_is_not_the_calls_processors_is_refused(tmp_path, returns, says):
    blockers = SessionDriver({"b": tmp_path}).blockers(a_test(tmp_path), lambda inputs, started: returns())
    assert blockers and says in blockers[0], blockers


def test_a_session_target_that_fails_is_refused(tmp_path):
    def broken(inputs, started):
        raise KeyError("no such agent")

    blockers = SessionDriver({"b": tmp_path}).blockers(a_test(tmp_path), broken)
    assert blockers and "could not be built" in blockers[0] and "no such agent" in blockers[0]


def test_the_call_processors_and_clip_pass(tmp_path):
    assert SessionDriver({"b": tmp_path}).blockers(a_test(tmp_path), session_of()) == []


def test_run_builds_this_driver_for_barge_in_tests_on_pipecat(tmp_path):
    from voiceregress.cli.config import load_config
    from voiceregress.cli.main import build_driver

    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ndriver: pipecat\ntarget: a:b\nsession: a:c\nrules: []\n", encoding="utf-8"
    )
    driver = build_driver(load_config(tmp_path / "voiceregress.yaml"), "barge_in", {"b": tmp_path})
    assert isinstance(driver, SessionDriver)


async def test_no_model_is_needed_and_the_pipeline_stops(tmp_path):
    started = time.monotonic()
    seen = await run(tmp_path, a_test(tmp_path), session_of())
    assert seen.heard and time.monotonic() - started < 8
    assert not [t for t in asyncio.all_tasks() if "pipecat" in repr(t.get_coro()).lower()]


class LateSTT(STTService):
    """Transcribes when the caller's speech stops, and takes a while, as Whisper does on a CPU."""

    async def run_stt(self, audio: bytes):
        yield None

    async def process_frame(self, frame, direction):
        from pipecat.frames.frames import VADUserStoppedSpeakingFrame

        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self.create_task(self._later())

    async def _later(self):
        await asyncio.sleep(1.5)
        await self.push_frame(TranscriptionFrame(" ".join(WORDS), "caller", "now"))


async def test_a_recogniser_that_transcribes_after_the_speech_stops_is_waited_for(tmp_path):
    seen = await run(tmp_path, a_test(tmp_path), session_of(stt=LateSTT(), speech_timeout=0.2))
    assert (seen.heard, seen.error) == (" ".join(WORDS), None)


async def test_messages_the_function_put_in_the_conversation_are_not_heard(tmp_path):
    build = session_of()

    def seeded(inputs, started):
        processors = build(inputs, started)
        processors[-1].context.add_message({"role": "user", "content": "An earlier line."})
        return processors

    seen = await run(tmp_path, a_test(tmp_path), seeded)
    assert (seen.heard, seen.error) == (" ".join(WORDS), None)


def test_a_session_target_with_something_not_a_processor_is_refused(tmp_path):
    def build(inputs, started):
        processors = session_of()(inputs, started)
        return [processors[0], "a filter", processors[-1]]

    blockers = SessionDriver({"b": tmp_path}).blockers(a_test(tmp_path), build)
    assert blockers and "not a Pipecat processor" in blockers[0]


async def test_a_turn_still_open_after_the_clip_is_waited_for(tmp_path):
    """The aggregator ends the turn 4 s after the speech: nothing happens meanwhile, and the words come then."""
    seen = await run(tmp_path, a_test(tmp_path), session_of(speech_timeout=4.0, stop_timeout=10.0))
    assert (seen.heard, seen.error) == (" ".join(WORDS), None)


async def test_a_turn_that_opens_only_with_a_late_transcript_is_waited_for(tmp_path):
    """Turns that start from the recogniser's words: none is open while Whisper transcribes after the speech."""
    from pipecat.turns.user_start.transcription_user_turn_start_strategy import TranscriptionUserTurnStartStrategy

    target = session_of(stt=LateSTT(), start=TranscriptionUserTurnStartStrategy)
    seen = await run(tmp_path, a_test(tmp_path), target)
    assert (seen.heard, seen.error) == (" ".join(WORDS), None)


# Review of Milestone 29.
class DelayedSTT(WordsSTT):
    """Gives each word 0.8 s after it was said, as a streaming recogniser's finals come."""

    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        if isinstance(frame, TranscriptionFrame):
            self.create_task(self._later(frame, direction))
            return
        await super().push_frame(frame, direction)

    async def _later(self, frame, direction):
        await asyncio.sleep(0.8)
        await STTService.push_frame(self, frame, direction)


async def test_touching_spans_are_one_stretch_of_speech(tmp_path):
    """The second span's start must not come before the first one's stop: the caller would be unmuted."""
    seen = await run(
        tmp_path, a_test(tmp_path, spans=((0, 1000), (1000, 2700))), session_of(mutes=[AlwaysUserMuteStrategy])
    )
    assert (seen.heard, seen.error) == ("", None)


async def test_the_agents_speech_past_the_clip_mutes_the_late_words(tmp_path):
    seen = await run(
        tmp_path, a_test(tmp_path, spans=((0, 3600),)), session_of(stt=DelayedSTT(), mutes=[AlwaysUserMuteStrategy])
    )
    assert (seen.heard, seen.error) == ("", None)


async def test_no_task_of_the_replay_is_left_running(tmp_path):
    await run(tmp_path, a_test(tmp_path), session_of())
    await asyncio.sleep(0.1)
    left = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
    assert not [t for t in left if "_play" in repr(t) or "speak" in repr(t)], left


async def test_touching_spans_never_say_the_agent_stopped_between_them(tmp_path):
    seen = []
    await run(tmp_path, a_test(tmp_path, spans=((300, 800), (800, 1300))), session_of(seen=seen))
    kinds = [s[1] for s in seen if s != "loud"]
    assert kinds.count("BotStartedSpeakingFrame") == kinds.count("BotStoppedSpeakingFrame") == 1, seen


# Milestone 31: the mute during tool calls.
def with_runs(case, runs):
    return parse(
        TestCase,
        {**case.model_dump(mode="json", exclude_none=True), "tool_runs": [{"from_ms": a, "to_ms": b} for a, b in runs]},
    )


async def test_a_mute_during_tool_calls_loses_the_words_said_while_a_tool_ran(tmp_path):
    from pipecat.turns.user_mute import FunctionCallUserMuteStrategy

    case = with_runs(a_test(tmp_path, spans=((0, 200),)), [(0, 1200)])
    muted = await run(tmp_path, case, session_of(mutes=[FunctionCallUserMuteStrategy]))
    assert muted.error is None and not {"one", "two", "three"} & set(muted.heard.split()), muted.heard
    assert muted.heard.split()[-3:] == ["eight", "nine", "ten"], muted.heard
    heard = await run(tmp_path, case, session_of())
    assert (heard.heard, heard.error) == (" ".join(WORDS), None)


async def test_a_tool_run_in_the_middle_of_the_line_mutes_only_its_words(tmp_path):
    """Words at 0.5, 0.7 ... 2.3 s; the run from 1.0 to 1.6 s: "four", "five" and "six" (1.1, 1.3, 1.5 s) are lost."""
    from pipecat.turns.user_mute import FunctionCallUserMuteStrategy

    case = with_runs(a_test(tmp_path, spans=((2600, 2700),)), [(1000, 1600)])
    seen = await run(tmp_path, case, session_of(mutes=[FunctionCallUserMuteStrategy]))
    words = seen.heard.split()
    assert seen.error is None and not {"four", "five", "six"} & set(words), seen.heard
    assert {"one", "two", "three", "eight", "nine", "ten"} <= set(words), seen.heard
