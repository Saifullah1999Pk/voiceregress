"""Original-audio replay on Pipecat: the clip goes into the agent's own recogniser, and what it heard is judged."""

import hashlib
import wave
from array import array

import pytest

pytest.importorskip("pipecat")
from pipecat.frames.frames import (
    ErrorFrame,
    InputAudioRawFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.services.stt_service import SegmentedSTTService, STTService

from voiceregress.adapters.pipecat.audio import AudioDriver
from voiceregress.schema.base import parse
from voiceregress.schema.cases import TestCase

RATE = 16000


def clip(tmp_path, seconds=1.0):
    path = tmp_path / "clips" / "a.wav"
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(array("h", [1000, -1000] * int(RATE * seconds / 2)).tobytes())
    return path


def case_for(path):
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
                "sample_rate": RATE,
                "from_ms": 0,
                "to_ms": 1000,
            },
            "caller_lines": ["Chicken tikka for 600."],
            "expect": [{"check": "heard", "pattern": "tikka"}],
        },
    )


class Whisperish(SegmentedSTTService):
    """Waits for the end of the caller's speech, as Pipecat's Whisper does."""

    def __init__(self, words="Chicken tikka for 600.", **kwargs):
        super().__init__(**kwargs)
        self.words, self.heard_bytes = words, 0

    async def run_stt(self, audio: bytes):
        self.heard_bytes = len(audio)
        if self.words is not None:
            yield TranscriptionFrame(self.words, "caller", "now")


class Streaming(STTService):
    """Gives its final words while the audio goes in, as a streaming service does."""

    def __init__(self, behaviour="ok", **kwargs):
        super().__init__(**kwargs)
        self.behaviour, self.frames = behaviour, 0

    async def run_stt(self, audio: bytes):
        yield None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self.frames += 1
            if self.frames == 20 and self.behaviour == "ok":
                await self.push_frame(TranscriptionFrame("chicken", "caller", "now"))
                await self.push_frame(TranscriptionFrame("tikka", "caller", "now"))
            if self.frames == 20 and self.behaviour == "error":
                await self.push_error("the recogniser's key was refused")


async def test_a_waiting_recogniser_hears_the_whole_clip_between_the_speech_signals(tmp_path):
    path = clip(tmp_path)
    recogniser = Whisperish()
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(path), lambda i, s: recogniser)
    assert (seen.heard, seen.error) == ("Chicken tikka for 600.", None)
    assert recogniser.heard_bytes >= RATE * 2  # the whole second of the clip was in the segment


async def test_a_streaming_recogniser_gives_its_finals_joined(tmp_path):
    seen = await AudioDriver({"t": tmp_path}, timeout=10).run(case_for(clip(tmp_path)), lambda i, s: Streaming())
    assert (seen.heard, seen.error) == ("chicken tikka", None)


@pytest.mark.parametrize(
    ("recogniser", "words"),
    [(lambda: Whisperish(words=None), "no final transcript"), (lambda: Streaming("error"), "key was refused")],
)
async def test_a_recogniser_that_never_answers_or_fails_could_not_run(tmp_path, recogniser, words):
    seen = await AudioDriver({"t": tmp_path}, timeout=3).run(case_for(clip(tmp_path)), lambda i, s: recogniser())
    assert seen.heard == "" and words in (seen.error or "")


def test_what_would_make_the_replay_meaningless_is_found_first(tmp_path):
    path = clip(tmp_path)
    driver = AudioDriver({"t": tmp_path})
    assert driver.blockers(case_for(path), lambda i, s: Whisperish()) == []
    assert "not a Pipecat STT" in driver.blockers(case_for(path), lambda i, s: object())[0]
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
