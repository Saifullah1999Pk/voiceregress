"""The LiveKit audio driver plays a clip into the agent's recogniser and reports what it heard."""

import asyncio
import hashlib
import wave
from array import array

import pytest

pytest.importorskip("livekit.agents")
from livekit import rtc
from livekit.agents import APIConnectionError, stt

from voiceregress.adapters.livekit.audio import AudioDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase


class FakeStream:
    def __init__(self, owner):
        self.owner, self.samples, self.ended = owner, 0, False

    def push_frame(self, frame):
        self.samples += frame.samples_per_channel

    def end_input(self):
        self.ended = True

    def __aiter__(self):
        return self._events()

    async def _events(self):
        if self.owner.hang:
            await asyncio.sleep(10)
        for text in self.owner.texts:
            yield stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", text)])
        if self.owner.fail:
            raise RuntimeError("gateway refused")

    async def aclose(self):
        pass


class FakeSTT(stt.STT):
    def __init__(self, texts=("chicken karahi for 1450",), streaming=True, hang=False, fail=False):
        super().__init__(capabilities=stt.STTCapabilities(streaming=streaming, interim_results=False))
        self.texts, self.hang, self.fail, self.closed, self.streams = list(texts), hang, fail, False, []

    @property
    def model(self):
        return "fake-nova"

    async def _recognize_impl(self, buffer, *, language=None, conn_options=None):
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[stt.SpeechData("en", " ".join(self.texts))]
        )

    def stream(self, *, language=None, conn_options=None):
        self.streams.append(FakeStream(self))
        return self.streams[-1]

    async def aclose(self):
        self.closed = True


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
    return AudioDriver({"a": tmp_path}, **options)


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
    seen = await driver(tmp_path, timeout=0.2).run(a_test(tmp_path), lambda i, s: FakeSTT(**options))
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
