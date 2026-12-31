"""The LiveKit audio driver plays a clip into the agent's recogniser and reports what it heard."""

import asyncio
import hashlib
import time
import wave
from array import array
from importlib.metadata import version

import pytest
from packaging.version import Version

pytest.importorskip("livekit.agents")
from livekit import rtc
from livekit.agents import APIConnectionError, stt

from voiceregress.adapters.livekit.audio import AudioDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase


class FakeStream:
    def __init__(self, owner):
        self.owner, self.samples, self.ended, self.closed, self.sizes = owner, 0, False, False, set()
        self.times = []

    def push_frame(self, frame):
        self.times.append(clock())
        self.samples += frame.samples_per_channel
        self.sizes.add(frame.samples_per_channel)

    def end_input(self):
        self.ended = True

    def __aiter__(self):
        return self._events()

    async def _events(self):
        # Changed test (reason): the clip now plays while the finals are read, and a fake that answered at once ended
        # the run mid-clip; a real stream gives its last finals once the input has ended (Milestone 11).
        while not self.ended:
            await sleep(0.02)
        if self.owner.hang:
            await asyncio.sleep(10)
        for kind in (stt.SpeechEventType.INTERIM_TRANSCRIPT, stt.SpeechEventType.END_OF_SPEECH) * self.owner.noise:
            yield stt.SpeechEvent(type=kind, alternatives=[stt.SpeechData("en", "chicken curry for 1415")])
        for text in self.owner.texts:
            yield stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", text)])
        if self.owner.fail:
            raise RuntimeError("gateway refused")

    async def aclose(self):
        self.closed = True


class FakeSTT(stt.STT):
    def __init__(self, texts=("chicken karahi for 1450",), streaming=True, hang=False, fail=False, noise=False):
        super().__init__(capabilities=stt.STTCapabilities(streaming=streaming, interim_results=False))
        self.texts, self.hang, self.fail, self.closed, self.streams = list(texts), hang, fail, False, []
        self.noise, self.options = noise, None

    @property
    def model(self):
        return "fake-nova"

    async def _recognize_impl(self, buffer, *, language=None, conn_options=None):
        self.options = conn_options
        if self.hang:
            await asyncio.sleep(10)
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", " ".join(self.texts))]
        )

    def stream(self, *, language=None, conn_options=None):
        self.options = conn_options
        self.streams.append(FakeStream(self))
        return self.streams[-1]

    async def aclose(self):
        self.closed = True


SPEED = 10  # the tests' clock runs this much faster than a real one: a 12 s clip plays in 1.2 s


def clock():
    return time.perf_counter() * SPEED


async def sleep(seconds):
    await asyncio.sleep(seconds / SPEED)


class SpokenPaceStream(stt.RecognizeStream):
    """LiveKit's gateway client in front of a recogniser that works through the audio at the speed it was spoken
    (AssemblyAI, Cartesia, measured 2026-12-29): a line's final comes 0.3 s after the line was spoken, counted from the
    first frame, and once the input has ended the stream ends 3 s after the last final (LiveKit 1.9.1 and 1.9.6,
    ``inference/stt.py``, ``FINAL_TRANSCRIPT_INACTIVITY_TIMEOUT``)."""

    def __init__(self, owner, conn_options):
        super().__init__(stt=owner, conn_options=conn_options, sample_rate=16000)
        self.owner = owner

    async def _run(self):
        lines, start, heard, ended, last = list(self.owner.lines), None, 0.0, asyncio.Event(), None

        async def take_input():
            nonlocal start, heard
            async for item in self._input_ch:
                if isinstance(item, rtc.AudioFrame):
                    start = clock() if start is None else start
                    heard += item.samples_per_channel / item.sample_rate
            ended.set()

        reader = asyncio.create_task(take_input())
        while True:  # once the input has ended it waits 3 s after the last final, even with nothing left to say
            spoken_by, text = lines[0] if lines else (float("inf"), "")
            if start is not None and heard >= spoken_by and clock() >= start + spoken_by + 0.3:
                self._event_ch.send_nowait(
                    stt.SpeechEvent(
                        type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", text)]
                    )
                )
                last = clock()
                lines.pop(0)
            elif ended.is_set() and (last is None or clock() >= last + 3):
                break  # the gateway client gives up waiting: the lines still to come are lost
            else:
                await sleep(0.02)
        await reader


class SpokenPaceSTT(stt.STT):
    def __init__(self, lines):
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=False))
        self.lines = lines

    async def _recognize_impl(self, buffer, *, language=None, conn_options=None):
        raise NotImplementedError

    def stream(self, *, language=None, conn_options=None):
        return SpokenPaceStream(self, conn_options)


def a_test(tmp_path, samples=16000):
    (tmp_path / "clips").mkdir(exist_ok=True)
    with wave.open(str(tmp_path / "clips/a.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(array("h", [5] * samples).tobytes())
    digest = hashlib.sha256((tmp_path / "clips/a.wav").read_bytes()).hexdigest()
    return parse(
        TestCase,
        {
            "schema_version": 1,
            "test_id": "a",
            "mode": "audio",
            "origin": {"call_id": "c", "rule": "heard", "event_seq": 4},
            "started_at": "2026-12-18T15:44:24+05:00",
            "clip": {"file": "clips/a.wav", "sha256": digest, "sample_rate": 16000, "from_ms": 0, "to_ms": 1000},
            "caller_lines": ["chicken karahi for 1450"],
            "expect": [{"check": "heard", "pattern": "karahi"}],
        },
    )


def driver(tmp_path, **options):
    """On the tests' fast clock: a clip plays in real time (Milestone 11), which on a real clock would take seconds."""
    return AudioDriver({"a": tmp_path}, **{"clock": clock, "sleep": sleep, **options})


async def test_the_clip_is_streamed_into_the_recogniser_and_what_it_heard_comes_back(tmp_path):
    case, recogniser = a_test(tmp_path), FakeSTT(texts=["chicken karahi", "for 1450"])
    seen = await driver(tmp_path).run(case, lambda inputs, started: recogniser)
    assert seen.heard == "chicken karahi for 1450" and seen.error is None and seen.model == "fake-nova"
    [stream] = recogniser.streams
    assert stream.ended and stream.samples >= 16000  # the whole clip, then silence to end the line
    assert recogniser.closed


async def test_a_recogniser_that_does_not_stream_gets_the_whole_clip(tmp_path):
    seen = await driver(tmp_path).run(a_test(tmp_path), lambda i, s: FakeSTT(streaming=False))
    assert seen.heard == "chicken karahi for 1450"


@pytest.mark.parametrize(("options", "words"), [({"hang": True}, "no answer"), ({"fail": True}, "gateway refused")])
async def test_a_recogniser_that_fails_is_an_error_not_a_failure(tmp_path, options, words):
    # Changed test (reason): 0.2 s on the tests' fast clock is 20 ms, one step of the Windows timer (Milestone 11)
    seen = await driver(tmp_path, timeout=2).run(a_test(tmp_path), lambda i, s: FakeSTT(**options))
    assert seen.error is not None and words in seen.error


def test_what_would_make_the_run_meaningless_is_found_first(tmp_path):
    case = a_test(tmp_path)
    good = lambda i, s: FakeSTT()  # noqa: E731
    assert driver(tmp_path).blockers(case, good) == []
    assert "not a LiveKit STT" in driver(tmp_path).blockers(case, lambda i, s: object())[0]
    assert "could not be built" in driver(tmp_path).blockers(case, lambda i, s: 1 / 0)[0]
    (tmp_path / "clips/a.wav").write_bytes(b"changed")
    assert "changed" in driver(tmp_path).blockers(case, good)[0]
    (tmp_path / "clips/a.wav").unlink()
    assert "no clip" in driver(tmp_path).blockers(case, good)[0]


class RealStream(stt.RecognizeStream):
    """LiveKit's own stream class: ends normally when the input ends, as the gateway does after a silence."""

    def __init__(self, owner, conn_options):
        super().__init__(stt=owner, conn_options=conn_options, sample_rate=16000)
        self.owner = owner

    async def _run(self):
        async for item in self._input_ch:
            if not isinstance(item, rtc.AudioFrame) and self.owner.answer is not None:
                self._event_ch.send_nowait(
                    stt.SpeechEvent(
                        type=stt.SpeechEventType.FINAL_TRANSCRIPT,
                        alternatives=[stt.SpeechData("en", self.owner.answer)],
                    )
                )
        if self.owner.fail:
            raise APIConnectionError("gateway gone")


class RealSTT(stt.STT):
    def __init__(self, answer=None, fail=False):
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=False))
        self.answer, self.fail, self.options = answer, fail, None

    async def _recognize_impl(self, buffer, *, language=None, conn_options=None):
        raise NotImplementedError

    def stream(self, *, language=None, conn_options=None):
        self.options = conn_options
        return RealStream(self, conn_options)


async def test_with_livekits_stream_what_was_heard_comes_back(tmp_path):
    recogniser = RealSTT(answer="chicken karahi")
    seen = await driver(tmp_path).run(a_test(tmp_path), lambda i, s: recogniser)
    assert seen.heard == "chicken karahi" and seen.error is None
    assert recogniser.options.max_retry == 0  # retrying is run's decision, as in transcript replay


@pytest.mark.parametrize(("options", "words"), [({}, "no final transcript"), ({"fail": True}, "gateway gone")])
async def test_a_recogniser_that_gives_no_answer_could_not_run(tmp_path, options, words):
    seen = await driver(tmp_path).run(a_test(tmp_path), lambda i, s: RealSTT(**options))
    assert seen.error is not None and words in seen.error


async def test_an_answer_with_no_words_is_what_was_heard(tmp_path):
    seen = await driver(tmp_path).run(a_test(tmp_path), lambda i, s: RealSTT(answer=""))
    assert seen.error is None and seen.heard == ""  # judged: "the recogniser heard nothing"


@pytest.mark.parametrize("streaming", [True, False])
async def test_the_recogniser_is_asked_once_and_waited_for_as_long_as_the_run(tmp_path, streaming):
    """LiveKit's best-effort drain ends normally after ``final_response_timeout`` (10 s by default): a slow recogniser
    would give half its words, judged as a failed test. With the run's own timeout, it is "no answer" instead."""
    recogniser = FakeSTT(streaming=streaming)
    await driver(tmp_path, timeout=45).run(a_test(tmp_path), lambda i, s: recogniser)
    assert recogniser.options.max_retry == 0  # retrying is run's decision
    # The option came in LiveKit 1.9.2 (before it, the drain is fixed); the driver leaves it out there (Milestone 34:
    # the oldest supported versions run in CI too). From 1.9.2 on, a LiveKit without it fails here.
    if streaming and Version(version("livekit-agents")) >= Version("1.9.2"):
        assert recogniser.options.final_response_timeout == 45


async def test_the_recogniser_has_livekits_http_session(tmp_path):
    """LiveKit's gateway takes its HTTP session from the job's context, which a replay has to open."""
    from livekit.agents import utils

    class NeedsSession(FakeSTT):
        def stream(self, *, language=None, conn_options=None):
            self.session = utils.http_context.http_session()
            return super().stream(language=language, conn_options=conn_options)

    recogniser = NeedsSession()
    seen = await driver(tmp_path).run(a_test(tmp_path), lambda i, s: recogniser)
    assert seen.error is None and recogniser.session.closed  # and closed after the run


@pytest.mark.parametrize("options", [{}, {"hang": True}, {"fail": True}])
async def test_the_stream_and_the_recogniser_are_closed_however_the_run_ends(tmp_path, options):
    recogniser = FakeSTT(**options)
    await driver(tmp_path, timeout=2).run(a_test(tmp_path), lambda i, s: recogniser)  # changed: as above
    assert recogniser.closed and recogniser.streams[0].closed


async def test_only_final_transcripts_are_what_was_heard(tmp_path):
    seen = await driver(tmp_path).run(a_test(tmp_path), lambda i, s: FakeSTT(noise=True))
    assert seen.heard == "chicken karahi for 1450"


async def test_the_clip_goes_in_whole_20_ms_frames_then_half_a_second_of_silence(tmp_path):
    recogniser = FakeSTT()
    await driver(tmp_path).run(a_test(tmp_path, samples=16010), lambda i, s: recogniser)
    [stream] = recogniser.streams
    assert stream.sizes == {320}  # 20 ms at 16 kHz
    assert stream.samples == 16010 + 8000 + 310  # the clip, 500 ms of silence, the last frame filled


def test_a_clip_that_is_not_a_wav_file_is_found_first(tmp_path):
    case = a_test(tmp_path)
    (tmp_path / "clips/a.wav").write_bytes(b"not a wav")
    case = case.model_copy(
        update={"clip": case.clip.model_copy(update={"sha256": hashlib.sha256(b"not a wav").hexdigest()})}
    )
    assert "not a WAV file" in driver(tmp_path).blockers(case, lambda i, s: FakeSTT())[0]


def test_an_older_livekit_without_a_final_response_deadline_is_asked_the_same_way(monkeypatch):
    """LiveKit 1.9.1 (order-agent's) has no ``final_response_timeout``: passing it would refuse every audio run."""
    import dataclasses

    import voiceregress.adapters.livekit.audio as module

    @dataclasses.dataclass(frozen=True)
    class OlderOptions:
        max_retry: int = 3
        timeout: float = 10.0

    monkeypatch.setattr(module, "APIConnectOptions", OlderOptions)
    assert module._once(45) == OlderOptions(max_retry=0, timeout=45)


# --- Milestone 11 (2026-12-29): the clip plays at the speed it was spoken

TWO_LINES = [(2.0, "the chicken tikka was for 600 rupees"), (9.0, "so for chicken karahi only")]


async def test_every_line_of_a_clip_is_heard_by_a_recogniser_working_at_the_speed_of_speech(tmp_path):
    """Pushed at once, the input ended before the second line was transcribed, and LiveKit's gateway client gave up
    3 s after the first final: only the first line was heard (AssemblyAI and Cartesia, 3 of 3 runs each)."""
    recogniser = SpokenPaceSTT(TWO_LINES)
    seen = await driver(tmp_path).run(a_test(tmp_path, samples=16000 * 12), lambda i, s: recogniser)
    assert seen.error is None and seen.heard == "the chicken tikka was for 600 rupees so for chicken karahi only"


async def test_each_frame_goes_in_when_its_time_comes_from_the_start_of_the_clip(tmp_path):
    recogniser = FakeSTT()
    await driver(tmp_path).run(a_test(tmp_path, samples=16000 * 2), lambda i, s: recogniser)
    [stream] = recogniser.streams
    times = stream.times
    assert len(times) == (2000 + 500) // 20  # the clip and the half second after it
    assert all(at >= times[0] + n * 0.02 - 0.001 for n, at in enumerate(times))  # never early
    assert times[-1] - times[0] < (len(times) - 1) * 0.02 + 1  # and the delays do not add up (100 ms real, for CI)


async def test_the_time_limit_counts_from_the_end_of_the_clip(tmp_path):
    """A 3.5 s clip with a 4 s limit: its last final comes 0.3 s after the line, and the gateway waits 3 s more."""
    recogniser = SpokenPaceSTT([(1.0, "chicken"), (2.5, "karahi")])
    seen = await driver(tmp_path, timeout=4).run(a_test(tmp_path, samples=16000 * 3), lambda i, s: recogniser)
    assert seen.error is None and seen.heard == "chicken karahi"


async def test_a_recogniser_that_does_not_answer_is_given_the_limit_after_the_clip_and_no_more(tmp_path):
    started = clock()
    seen = await driver(tmp_path, timeout=2).run(a_test(tmp_path, samples=16000 * 3), lambda i, s: FakeSTT(hang=True))
    assert seen.error is not None and "no answer" in seen.error
    assert 3.5 + 2 - 0.2 <= clock() - started < 3.5 + 2 + 2.5  # a sleep can end one timer step early


class RefusingStream(stt.RecognizeStream):
    def __init__(self, owner, conn_options):
        super().__init__(stt=owner, conn_options=conn_options, sample_rate=16000)

    async def _run(self):
        raise APIConnectionError("gateway gone")


class RefusingSTT(RealSTT):
    def stream(self, *, language=None, conn_options=None):
        self.options = conn_options
        return RefusingStream(self, conn_options)


async def test_a_recogniser_that_fails_while_the_clip_plays_stops_the_run_then(tmp_path):
    started = clock()
    seen = await driver(tmp_path).run(a_test(tmp_path, samples=16000 * 20), lambda i, s: RefusingSTT())
    assert seen.error is not None and "gateway gone" in seen.error
    assert clock() - started < 5  # not after the 20 s clip


# --- Milestone 11's review (2026-12-29)


class EndsEarlyStream(stt.RecognizeStream):
    """A plugin whose server closes the connection after a while: its stream ends normally, the clip still playing."""

    def __init__(self, owner, conn_options):
        super().__init__(stt=owner, conn_options=conn_options, sample_rate=16000)

    async def _run(self):
        frames = 0
        async for item in self._input_ch:
            frames += isinstance(item, rtc.AudioFrame)
            if frames == 25:
                self._event_ch.send_nowait(
                    stt.SpeechEvent(
                        type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", "first part")]
                    )
                )
                return


class EndsEarlySTT(RealSTT):
    def stream(self, *, language=None, conn_options=None):
        return EndsEarlyStream(self, conn_options)


async def test_a_recogniser_that_stops_listening_before_the_clip_ends_could_not_run(tmp_path):
    """Before, the whole clip went in first and a push into the closed stream failed; now its partial words would
    have been judged as what it heard: a failed test for a run that did not happen."""
    seen = await driver(tmp_path).run(a_test(tmp_path, samples=16000 * 10), lambda i, s: EndsEarlySTT())
    assert seen.error is not None and "before the clip ended" in seen.error


class PushFails(FakeStream):
    def push_frame(self, frame):
        if len(self.times) == 10:
            raise ValueError("cannot resample this frame")
        super().push_frame(frame)


class PushFailsSTT(FakeSTT):
    def stream(self, *, language=None, conn_options=None):
        self.options = conn_options
        self.streams.append(PushFails(self))
        return self.streams[-1]


async def test_a_frame_that_cannot_go_in_stops_the_run_at_once_and_the_stream_is_closed(tmp_path):
    recogniser, started = PushFailsSTT(hang=True), clock()
    seen = await driver(tmp_path, timeout=1).run(a_test(tmp_path, samples=16000 * 2), lambda i, s: recogniser)
    assert seen.error is not None and "cannot resample" in seen.error
    assert clock() - started < 1.5  # not after the clip and the limit
    assert recogniser.streams[0].closed


async def test_a_callers_own_time_limit_is_its_own_and_the_stream_is_still_closed(tmp_path):
    recogniser = FakeSTT(hang=True)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(driver(tmp_path).run(a_test(tmp_path, samples=16000 * 5), lambda i, s: recogniser), 0.1)
    assert recogniser.streams[0].closed


class SlowToClose(FakeStream):
    async def aclose(self):
        await sleep(5)
        self.closed = True


class SlowToCloseSTT(FakeSTT):
    def stream(self, *, language=None, conn_options=None):
        self.streams.append(SlowToClose(self))
        return self.streams[-1]


async def test_a_caller_that_cancels_while_the_run_cleans_up_gets_its_cancellation(tmp_path):
    """The limit runs out (1.5 s), closing the stream takes 5 s, and the caller cancels in between: that is a
    cancellation, not "no answer"."""
    run = asyncio.ensure_future(
        driver(tmp_path, timeout=0.5).run(a_test(tmp_path), lambda i, s: SlowToCloseSTT(hang=True))
    )
    await sleep(3)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


async def test_a_recogniser_that_does_not_stream_keeps_the_limit_it_had(tmp_path):
    started = clock()
    seen = await driver(tmp_path, timeout=2).run(
        a_test(tmp_path, samples=16000 * 10), lambda i, s: FakeSTT(streaming=False, hang=True)
    )
    assert seen.error is not None and "no answer" in seen.error
    assert clock() - started < 2 + 1.5  # given the whole clip at once: not the clip's 10 s more


class ClosesOnAFrame(FakeStream):
    """Its server closes the connection at frame 25: that push fails, and the stream's end reaches the listener a
    moment later (the race the grace period is for)."""

    def push_frame(self, frame):
        if len(self.times) == 25:
            self.ended = True
            raise RuntimeError("ClosesOnAFrame is closed")
        super().push_frame(frame)

    async def _events(self):
        while not self.ended:
            await sleep(0.02)
        await sleep(0.1)
        yield stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", "first")])


class ClosesOnAFrameSTT(FakeSTT):
    def stream(self, *, language=None, conn_options=None):
        self.streams.append(ClosesOnAFrame(self))
        return self.streams[-1]


async def test_a_recogniser_that_closes_as_a_frame_goes_in_stopped_listening(tmp_path):
    seen = await driver(tmp_path).run(a_test(tmp_path, samples=16000 * 5), lambda i, s: ClosesOnAFrameSTT())
    assert seen.error is not None and "before the clip ended" in seen.error


async def test_what_the_recogniser_heard_reaches_the_agents_model(tmp_path):
    """Milestone 24 on LiveKit: the real audio and transcript drivers, chained as `run` chains them."""
    from typing import Any

    from livekit.agents import Agent, llm

    from voiceregress.adapters.livekit.transcript import TranscriptDriver
    from voiceregress.evaluation.checks import judge
    from voiceregress.regression.chain import ThenAgentDriver

    class Echo(llm.LLM):
        """Says back the caller's last line."""

        asked: Any = None

        @property
        def model(self) -> str:
            return "echo-1"

        def chat(self, *, chat_ctx, tools=None, conn_options=None, **_: Any):
            Echo.asked = chat_ctx

            class Stream(llm.LLMStream):
                async def _run(self) -> None:
                    line = chat_ctx.items[-1].text_content
                    self._event_ch.send_nowait(llm.ChatChunk(id="1", delta=llm.ChoiceDelta(content=f"One {line}")))

            return Stream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)

    data = a_test(tmp_path).model_dump(mode="json", exclude_none=True)
    case = parse(TestCase, {**data, "mode": "audio_then_agent", "expect": [{"check": "not_said", "pattern": "kadai"}]})
    agent = lambda i, s: Agent(instructions="Take orders.", llm=Echo())  # noqa: E731
    mishears = lambda i, s: FakeSTT(texts=["chicken kadai", "for 1450"])  # noqa: E731
    chain = ThenAgentDriver(driver(tmp_path), mishears, TranscriptDriver())
    assert chain.blockers(case, agent) == []
    seen = await chain.run(case, agent)
    assert (seen.heard, seen.said, seen.model, seen.error) == (
        "chicken kadai for 1450",
        "One chicken kadai for 1450",
        "fake-nova -> echo-1",  # changed in review: the recogniser's model, then the agent's
        None,
    )
    assert Echo.asked.items[-1].text_content == "chicken kadai for 1450"
    assert judge(case, seen) == ["after hearing 'chicken kadai for 1450': the agent said 'kadai' and must not"]
