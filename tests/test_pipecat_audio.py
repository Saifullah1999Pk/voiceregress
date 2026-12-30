"""Original-audio replay on Pipecat: the clip goes into the agent's own recogniser, and what it heard is judged."""

import asyncio
import hashlib
import time
import wave
from array import array

import pytest

pytest.importorskip("pipecat")
from pipecat.frames.frames import (
    CancelFrame,
    ErrorFrame,
    InputAudioRawFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.stt_service import SegmentedSTTService, STTService

from voiceregress.adapters.pipecat.audio import AudioDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase

RATE = 16000


def clip(tmp_path, seconds=1.0, rate=RATE, channels=1):
    path = tmp_path / "clips" / "a.wav"
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(array("h", [1000, -1000] * channels * int(rate * seconds / 2)).tobytes())
    return path


def case_for(path, rate=RATE):
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "t",
            "mode": "audio",
            "origin": {"call_id": "c", "rule": "heard", "event_seq": 4},
            "started_at": "2026-12-18T15:44:24+05:00",
            "clip": {
                "file": "clips/a.wav",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "sample_rate": rate,
                "from_ms": 0,
                "to_ms": 1000,
            },
            "caller_lines": ["Chicken tikka for 600."],
            "expect": [{"check": "heard", "pattern": "tikka"}],
        },
    )


class Whisperish(SegmentedSTTService):
    """Waits for the end of the caller's speech, as Pipecat's Whisper does."""

    def __init__(self, words="Chicken tikka for 600.", delay=0.0, fail_to_start=False, fail=False, lose=False, **kw):
        super().__init__(**kw)
        self.words, self.heard_bytes, self.delay = words, 0, delay
        self.fail_to_start, self.fail, self.lose = fail_to_start, fail, lose

    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        if self.lose and isinstance(frame, TranscriptionFrame):
            return  # its words never reach the collector: as words still on their way at the time limit
        await super().push_frame(frame, direction)

    async def start(self, frame):
        if self.fail_to_start:
            raise RuntimeError("the model file is missing")
        await super().start(frame)

    async def run_stt(self, audio: bytes):
        self.heard_bytes = len(audio)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("out of memory")
        if self.words is not None:
            yield TranscriptionFrame(self.words, "caller", "now")


class Streaming(STTService):
    """Gives its final words while the audio goes in, as a streaming service does."""

    def __init__(self, behaviour="ok", **kwargs):
        super().__init__(**kwargs)
        self.behaviour, self.frames = behaviour, 0
        self.later: list = []

    async def run_stt(self, audio: bytes):
        yield None

    async def process_frame(self, frame, direction):
        if isinstance(frame, CancelFrame) and self.behaviour == "wont_stop":
            await asyncio.sleep(3)  # holds the pipeline's cancel up
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self.frames += 1
            if self.frames == 20 and self.behaviour == "ok":
                await self.push_frame(TranscriptionFrame("chicken", "caller", "now"))
                await self.push_frame(TranscriptionFrame("tikka", "caller", "now"))
            if self.frames >= 20 and self.behaviour == "error":
                await self.push_error("the recogniser's key was refused")  # on every frame: shown once
            if self.frames == 20 and self.behaviour == "each_finalized":  # Google's and Azure's: every final marked
                await self.push_frame(TranscriptionFrame("the chicken tikka", "caller", "now", finalized=True))
                self.later.append(asyncio.create_task(self._after(0.3, "was for 600", finalized=True)))
            if self.frames == 20 and self.behaviour == "marked_by_frame":  # Deepgram's empty finalize answer
                from pipecat.frames.frames import TranscriptionFinalizedFrame

                await self.push_frame(TranscriptionFrame("chicken tikka", "caller", "now"))
                await self.push_frame(TranscriptionFinalizedFrame())
            if self.frames == 20 and self.behaviour == "untidy":
                await self.push_frame(TranscriptionFrame("  chicken ", "caller", "now"))
                await self.push_frame(TranscriptionFrame("", "caller", "now"))
                await self.push_frame(TranscriptionFrame("tikka", "caller", "now", finalized=True))
            if self.frames == 20 and self.behaviour == "wont_stop":
                await self.push_frame(TranscriptionFrame("chicken tikka", "caller", "now", finalized=True))
            if self.frames == 20 and self.behaviour == "finalized_empty":  # the line ended with no words
                from pipecat.frames.frames import TranscriptionFinalizedFrame

                await self.push_frame(TranscriptionFinalizedFrame())
            if self.frames == 20 and self.behaviour == "error_down":
                await self.push_frame(ErrorFrame("the stream broke"))
            if self.frames == 20 and self.behaviour in ("late", "finalized"):
                await self.push_frame(TranscriptionFrame("the chicken", "caller", "now"))
                if self.behaviour == "late":
                    self.later.append(asyncio.create_task(self._late()))
                else:
                    await self.push_frame(TranscriptionFrame("tikka", "caller", "now", finalized=True))

    async def _after(self, seconds, text, **kwargs):
        await asyncio.sleep(seconds)
        await self.push_frame(TranscriptionFrame(text, "caller", "now", **kwargs))

    async def _late(self):
        await asyncio.sleep(2.0)  # a second final, two seconds after the first, ending the line
        await self.push_frame(TranscriptionFrame("tikka was for 600", "caller", "now", finalized=True))


async def test_a_waiting_recogniser_hears_the_whole_clip_between_the_speech_signals(tmp_path):
    path = clip(tmp_path)
    recogniser = Whisperish()
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(path), lambda i, s: recogniser)
    assert (seen.heard, seen.error) == ("Chicken tikka for 600.", None)
    # the second of clip, the driver's half second of silence, the service's own half second, and a WAV header
    assert recogniser.heard_bytes == RATE * 2 * 2 + 44


async def test_a_streaming_recogniser_gives_its_finals_joined(tmp_path):
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(clip(tmp_path)), lambda i, s: Streaming())
    assert (seen.heard, seen.error) == ("chicken tikka", None)


async def test_a_waiting_recogniser_that_heard_no_words_heard_nothing_at_once(tmp_path):
    """Whisper sends nothing for no words; that is a hearing to judge ("heard nothing"), not an outage (as LiveKit)."""
    started = time.monotonic()
    seen = await AudioDriver({"t": tmp_path}, timeout=30).run(case_for(clip(tmp_path)), lambda i, s: Whisperish(None))
    assert (seen.heard, seen.error) == ("", None)
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(("behaviour", "words"), [("silent", "no final transcript"), ("error", "key was refused")])
async def test_a_streaming_recogniser_that_never_answers_or_fails_could_not_run(tmp_path, behaviour, words):
    seen = await AudioDriver({"t": tmp_path}, timeout=3).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming(behaviour)
    )
    assert seen.heard == "" and words in (seen.error or "")
    assert (seen.error or "").count(words) <= 1


async def test_a_late_final_is_waited_for_until_the_line_is_finalized(tmp_path):
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(clip(tmp_path)), lambda i, s: Streaming("late"))
    assert seen.heard == "the chicken tikka was for 600"


async def test_the_end_of_the_line_ends_the_listening(tmp_path):
    started = time.monotonic()
    seen = await AudioDriver({"t": tmp_path}, timeout=30).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming("finalized")
    )
    assert seen.heard == "the chicken tikka"
    assert time.monotonic() - started < 2.5  # a short quiet after the final marked finalized, not the long one


def test_what_would_make_the_replay_meaningless_is_found_first(tmp_path):
    path = clip(tmp_path)
    driver = AudioDriver({"t": tmp_path})
    assert driver.blockers(case_for(path), lambda i, s: Whisperish()) == []
    assert "not a Pipecat STT" in driver.blockers(case_for(path), lambda i, s: object())[0]
    assert "sample rate" in driver.blockers(case_for(path), lambda i, s: Whisperish(sample_rate=8000))[0]
    changed = case_for(path)
    path.write_bytes(path.read_bytes() + b"\x00\x00")
    assert "has changed" in driver.blockers(changed, lambda i, s: Whisperish())[0]


def test_the_cli_builds_it_for_a_pipecat_project(tmp_path):
    from voiceregress.cli.config import load_config
    from voiceregress.cli.main import build_driver

    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ndriver: pipecat\ntarget: a:b\nrecogniser: a:c\nrules: []\n", encoding="utf-8"
    )
    driver = build_driver(load_config(tmp_path / "voiceregress.yaml"), "audio", {})
    assert isinstance(driver, AudioDriver)


def test_the_frames_mark_the_speech(tmp_path):
    from voiceregress.adapters.pipecat.audio import _frames
    from voiceregress.store.audio import read_wav

    frames = _frames(read_wav(clip(tmp_path)))
    assert isinstance(frames[0], VADUserStartedSpeakingFrame) and isinstance(frames[-1], VADUserStoppedSpeakingFrame)
    audio = [f for f in frames if isinstance(f, InputAudioRawFrame)]
    assert all(f.sample_rate == RATE and len(f.audio) == RATE * 2 // 50 for f in audio)  # 20 ms each
    assert len(audio) == 75  # one second of clip and half a second of silence
    assert not any(isinstance(f, ErrorFrame) for f in frames)


@pytest.mark.parametrize("delay", [1000, 6])
async def test_a_waiting_recogniser_that_does_not_answer_in_time_could_not_run(tmp_path, delay):
    started = time.monotonic()
    seen = await AudioDriver({"t": tmp_path}, timeout=3).run(
        case_for(clip(tmp_path)), lambda i, s: Whisperish(delay=delay)
    )
    assert seen.heard == "" and "no final transcript within 3 s" in (seen.error or "")
    assert time.monotonic() - started < 15


@pytest.mark.parametrize(
    ("options", "words"),
    [({"fail_to_start": True}, "no final transcript within 3 s"), ({"fail": True}, "out of memory")],
)
async def test_a_waiting_recogniser_that_fails_could_not_run(tmp_path, options, words):
    started = time.monotonic()
    seen = await AudioDriver({"t": tmp_path}, timeout=3).run(
        case_for(clip(tmp_path)), lambda i, s: Whisperish(**options)
    )
    assert seen.heard == "" and seen.error is not None and words in seen.error
    assert time.monotonic() - started < 15


async def test_a_recogniser_that_marks_every_final_is_heard_to_the_end(tmp_path):
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming("each_finalized")
    )
    assert seen.heard == "the chicken tikka was for 600"


async def test_a_streaming_recogniser_is_heard_soon_after_its_words(tmp_path):
    for behaviour in ("ok", "marked_by_frame"):
        started = time.monotonic()
        seen = await AudioDriver({"t": tmp_path}, timeout=30).run(
            case_for(clip(tmp_path)), lambda i, s, b=behaviour: Streaming(b)
        )
        assert seen.heard == "chicken tikka"
        assert time.monotonic() - started < (2.5 if behaviour == "marked_by_frame" else 6)


async def test_finals_are_trimmed_and_empty_ones_left_out(tmp_path):
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming("untidy")
    )
    assert seen.heard == "chicken tikka"


async def test_an_error_sent_downstream_could_not_run(tmp_path):
    seen = await AudioDriver({"t": tmp_path}, timeout=3).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming("error_down")
    )
    assert "the stream broke" in (seen.error or "")


async def test_a_clip_at_its_own_rate_reaches_the_recogniser_at_that_rate(tmp_path):
    path = clip(tmp_path, rate=8000)
    recogniser = Whisperish()
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(path, rate=8000), lambda i, s: recogniser)
    assert seen.error is None and recogniser.sample_rate == 8000
    assert recogniser.heard_bytes == 8000 * 2 * 2 + 44  # one second, two half seconds of silence, a WAV header


async def test_the_recognisers_model_is_named(tmp_path):
    from types import SimpleNamespace

    whisper = Whisperish()
    whisper._settings = SimpleNamespace(model="small")
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(clip(tmp_path)), lambda i, s: whisper)
    assert seen.model == "small"
    named = Whisperish()
    named._settings, named.model_name = None, "base"
    assert (
        await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(clip(tmp_path)), lambda i, s: named)
    ).model == "base"


async def test_a_recogniser_that_cannot_be_built_at_run_time_could_not_run(tmp_path):
    def broken(inputs, started):
        raise RuntimeError("no model")

    seen = await AudioDriver({"t": tmp_path}, timeout=3).run(case_for(clip(tmp_path)), broken)
    assert "no model" in (seen.error or "")


def test_more_that_would_make_the_replay_meaningless_is_found_first(tmp_path):
    path = clip(tmp_path)
    driver = AudioDriver({"t": tmp_path})
    case = case_for(path)
    assert "could not be built" in driver.blockers(case, lambda i, s: 1 / 0)[0]
    assert driver.blockers(case, lambda i, s: Streaming(sample_rate=8000)) == []  # it resamples what it is given
    path.write_bytes(b"not a wav")
    unreadable = case.model_copy(
        update={"clip": case.clip.model_copy(update={"sha256": hashlib.sha256(b"not a wav").hexdigest()})}
    )
    assert "not a WAV file" in driver.blockers(unreadable, lambda i, s: Whisperish())[0]
    path.unlink()
    assert "there is no clip" in driver.blockers(case, lambda i, s: Whisperish())[0]


async def test_a_stereo_clip_is_heard_from_its_first_track(tmp_path):
    path = clip(tmp_path, channels=2)
    recogniser = Whisperish()
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(path), lambda i, s: recogniser)
    assert seen.error is None and recogniser.heard_bytes == RATE * 2 * 2 + 44


def test_a_clip_that_does_not_fill_its_last_frame_is_padded(tmp_path):
    from voiceregress.adapters.pipecat.audio import _frames
    from voiceregress.store.audio import read_wav

    audio = [f for f in _frames(read_wav(clip(tmp_path, seconds=1.01))) if isinstance(f, InputAudioRawFrame)]
    assert {len(f.audio) for f in audio} == {RATE * 2 // 50}


def test_the_configured_time_limit_reaches_the_driver(tmp_path):
    from voiceregress.cli.config import load_config
    from voiceregress.cli.main import build_driver

    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ndriver: pipecat\ntarget: a:b\nrecogniser: a:c\ntimeout: 7\nrules: []\n", encoding="utf-8"
    )
    assert build_driver(load_config(tmp_path / "voiceregress.yaml"), "audio", {})._timeout == 7


async def test_a_pipeline_that_does_not_stop_could_not_run(tmp_path, monkeypatch):
    from voiceregress.adapters.pipecat import audio

    monkeypatch.setattr(audio, "STOP_SECS", 0.5)
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming("wont_stop")
    )
    assert (seen.heard, seen.error) == ("", "the replay's pipeline did not stop within 0.5 s")
    await asyncio.sleep(3)  # let the held-up pipeline finish before the test's loop closes


async def test_a_waiting_recogniser_is_heard_once_all_its_words_have_arrived(tmp_path):
    """Its transcription can end before the last of its words has travelled to the collector."""
    from voiceregress.adapters.pipecat.audio import _Heard

    heard = _Heard()
    heard.transcribed, heard.expected, heard.finals = True, 2, ["chicken"]
    waiting = asyncio.create_task(AudioDriver({"t": tmp_path}, timeout=10)._transcribed(heard))
    await asyncio.sleep(0.2)
    assert not waiting.done()
    heard.finals.append("tikka")
    heard.changed.set()
    await asyncio.wait_for(waiting, 1)


async def test_words_still_on_their_way_at_the_time_limit_could_not_run(tmp_path):
    """Its transcription ended with a final that never reached the collector: not a hearing of nothing."""
    seen = await AudioDriver({"t": tmp_path}, timeout=1).run(
        case_for(clip(tmp_path)), lambda i, s: Whisperish(lose=True)
    )
    assert (seen.heard, seen.error) == ("", "the recogniser gave no final transcript within 1 s")


async def test_a_line_finalized_with_no_words_heard_nothing(tmp_path):
    """As a segmented recogniser with no words, and as LiveKit: a hearing of nothing, judged."""
    started = time.monotonic()
    seen = await AudioDriver({"t": tmp_path}, timeout=30).run(
        case_for(clip(tmp_path)), lambda i, s: Streaming("finalized_empty")
    )
    assert (seen.heard, seen.error) == ("", None)
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("kind", [Streaming, Whisperish])
async def test_a_pipeline_that_fails_could_not_run_at_once(tmp_path, monkeypatch, kind):
    from voiceregress.adapters.pipecat import audio

    class Broken:
        def __init__(self, **kwargs):
            pass

        async def run(self, task):
            raise RuntimeError("the pipeline broke")

    monkeypatch.setattr(audio, "PipelineRunner", Broken)
    started = time.monotonic()
    seen = await AudioDriver({"t": tmp_path}, timeout=30).run(case_for(clip(tmp_path)), lambda i, s: kind())
    assert "the pipeline broke" in (seen.error or "")
    assert time.monotonic() - started < 5


async def test_what_the_recogniser_heard_reaches_the_agents_model(tmp_path):
    """Milestone 24 on Pipecat: the real audio and transcript drivers, chained as `run` chains them."""
    from pipecat.frames.frames import LLMContextFrame, LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.services.llm_service import LLMService

    from voiceregress.adapters.pipecat.transcript import ReplayAgent, TranscriptDriver
    from voiceregress.evaluation.checks import judge
    from voiceregress.regression.chain import ThenAgentDriver

    class Echo(LLMService):
        """Says back the caller's last line."""

        seen: list = []

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if not isinstance(frame, LLMContextFrame):
                await self.push_frame(frame, direction)
                return
            Echo.seen = frame.context.get_messages()
            await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(LLMTextFrame(f"One {Echo.seen[-1]['content']}"))
            await self.push_frame(LLMFullResponseEndFrame())

    data = case_for(clip(tmp_path)).model_dump(mode="json", exclude_none=True)
    history = [{"type": "turn", "speaker": "agent", "text": "What would you like?"}]
    case = parse(
        TestCase,
        {
            **data,
            "mode": "audio_then_agent",
            "history": history,
            "expect": [{"check": "not_said", "pattern": "pickup"}],
        },
    )
    context = [{"role": "system", "content": "Take orders."}]
    agent = lambda i, s: ReplayAgent(llm=Echo(), context=LLMContext(messages=list(context)))  # noqa: E731
    mishears = lambda i, s: Whisperish("chicken pickup for 600.")  # noqa: E731
    driver = ThenAgentDriver(AudioDriver({"t": tmp_path}, timeout=10), mishears, TranscriptDriver(timeout=10))
    assert driver.blockers(case, agent) == []
    seen = await driver.run(case, agent)
    assert (seen.heard, seen.said, seen.error) == ("chicken pickup for 600.", "One chicken pickup for 600.", None)
    assert [m["role"] for m in Echo.seen] == ["system", "assistant", "user"]
    assert judge(case, seen) == ["after hearing 'chicken pickup for 600.': the agent said 'pickup' and must not"]
