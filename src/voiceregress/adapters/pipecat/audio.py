"""Original-audio replay on Pipecat: what the agent's recogniser hears in the caller's clip (ADR-08).

The recogniser target builds the agent's own speech-to-text service. It runs alone, between a catcher of its errors
and a collector of its words, at the clip's sample rate. The clip goes in between the voice-activity signals a call's
VAD would send (a segmented recogniser such as Whisper transcribes when the speech stops), as 20 ms frames, then half a
second of silence. What it heard is its final transcripts, joined:
- a recogniser that transcribes when the speech stops (segmented, such as Whisper) gets the end of the stream after the
  clip, so it is heard once the pipeline has ended; no words is a hearing of nothing (a failure), as on LiveKit;
- a streaming one is heard when it marks the line as finalized, or after a quiet when it never does; no final at all
  in the time limit is an error.
"""

from __future__ import annotations

import asyncio
import hashlib
from array import array
from pathlib import Path
from typing import Any, Literal

from pipecat.frames.frames import (
    EndFrame,
    ErrorFrame,
    Frame,
    InputAudioRawFrame,
    TranscriptionFinalizedFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.stt_service import SegmentedSTTService, STTService

from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation, Target
from voiceregress.store.audio import Audio, AudioError, read_wav

FRAME_MS = 20
TAIL_MS = 500
QUIET_SECS = 3.0  # a streaming recogniser that never marks a line finalized: the quiet after its last final


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


def _frames(audio: Audio) -> list[Frame]:
    size = audio.rate * FRAME_MS // 1000
    samples = array("h", audio.samples)
    samples.extend([0] * (audio.rate * TAIL_MS // 1000))
    samples.extend([0] * (-len(samples) % size))
    chunks: list[Frame] = [
        InputAudioRawFrame(audio=samples[i : i + size].tobytes(), sample_rate=audio.rate, num_channels=1)
        for i in range(0, len(samples), size)
    ]
    return [VADUserStartedSpeakingFrame(), *chunks, VADUserStoppedSpeakingFrame()]


class _Errors(FrameProcessor):
    """Before the recogniser: its errors travel upstream."""

    def __init__(self, heard: _Heard) -> None:
        super().__init__()
        self._heard = heard

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame) and direction == FrameDirection.UPSTREAM:
            self._heard.fail(str(frame.error))
        await self.push_frame(frame, direction)


class _Heard(FrameProcessor):
    """After the recogniser: its final transcripts."""

    def __init__(self) -> None:
        super().__init__()
        self.finals: list[str] = []
        self.errors: list[str] = []
        self.finalized = False
        self.changed = asyncio.Event()

    def fail(self, error: str) -> None:
        if (text := error[:300]) not in self.errors:  # a failing service may repeat it on every frame
            self.errors.append(text)
        self.changed.set()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame):
            self.fail(str(frame.error))
        elif isinstance(frame, TranscriptionFrame):  # an interim one is another class
            self.finals.append(frame.text.strip())
            self.finalized = self.finalized or bool(getattr(frame, "finalized", False))
            self.changed.set()
        elif isinstance(frame, TranscriptionFinalizedFrame):
            self.finalized = True
            self.changed.set()
        await self.push_frame(frame, direction)


class AudioDriver:
    """``folders`` says where each test's file is: a clip's path is relative to it."""

    def __init__(self, folders: dict[str, Path], timeout: float = 30.0) -> None:
        self._folders = folders
        self._timeout = timeout

    @property
    def mode(self) -> Literal["transcript", "audio"]:
        return "audio"

    def _clip(self, case: TestCase) -> Path:
        assert case.clip is not None  # the schema requires it in an audio test
        return self._folders.get(case.test_id, Path(".")) / case.clip.file

    def blockers(self, case: TestCase, target: Target) -> list[str]:
        if case.mode != self.mode or case.clip is None:
            return [f"{case.mode} replay is not supported by this driver"]
        path = self._clip(case)
        if not path.exists():
            return [f"there is no clip {path}"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != case.clip.sha256:
            return [f"the clip {path} has changed since the test was written"]
        try:
            read_wav(path)
            recogniser = target(case.agent_inputs, case.started_at)
        except AudioError as exc:
            return [str(exc)]
        except (Exception, SystemExit) as exc:
            return [f"the recogniser could not be built: {_reason(exc)}"]
        if not isinstance(recogniser, STTService):
            return [f"the recogniser target returned {type(recogniser).__name__}, not a Pipecat STT service"]
        fixed = getattr(recogniser, "_init_sample_rate", None)
        if fixed and fixed != case.clip.sample_rate:  # it would hear the clip at the wrong speed
            return [f"the recogniser takes {fixed} Hz audio, and the clip's sample rate is {case.clip.sample_rate} Hz"]
        return []

    async def run(self, case: TestCase, target: Target) -> Observation:
        recogniser: Any = None
        try:
            audio = read_wav(self._clip(case))
            recogniser = target(case.agent_inputs, case.started_at)
            heard = _Heard()
            task = PipelineTask(
                Pipeline([_Errors(heard), recogniser, heard]), params=PipelineParams(audio_in_sample_rate=audio.rate)
            )
            runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
            segmented = isinstance(recogniser, SegmentedSTTService)
            ended = False
            try:
                for frame in _frames(audio):
                    await task.queue_frame(frame)
                if segmented:  # it transcribes when the speech stops, before the end of the stream reaches it
                    await task.queue_frame(EndFrame())
                    ended = await self._until(runner, heard)
                else:
                    await self._listen(heard)
            finally:
                if not runner.done():
                    await task.cancel()
                await asyncio.wait_for(runner, 10)
        except TimeoutError:
            return Observation(error="the replay's pipeline did not stop within 10 s")
        except Exception as exc:
            return Observation(error=_reason(exc))
        model = _model(recogniser)
        if heard.errors:
            return Observation(error="; ".join(heard.errors), model=model)
        if not heard.finals and not ended:  # a segmented one that ended with no words heard nothing
            return Observation(error=f"the recogniser gave no final transcript within {self._timeout:g} s", model=model)
        return Observation(heard=" ".join(f for f in heard.finals if f), model=model)

    async def _until(self, runner: asyncio.Task[None], heard: _Heard) -> bool:
        """A segmented recogniser: until the pipeline has ended (it transcribed first), an error, or the time limit.
        True when it ended."""
        failed = asyncio.ensure_future(_errors(heard))
        try:
            await asyncio.wait({runner, failed}, timeout=self._timeout, return_when=asyncio.FIRST_COMPLETED)
        finally:
            failed.cancel()
        return runner.done()

    async def _listen(self, heard: _Heard) -> None:
        """A streaming recogniser: until an error, the line marked finalized, or a quiet after its last final; at most
        the driver's time limit."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout
        while not heard.errors and not heard.finalized and loop.time() < deadline:
            heard.changed.clear()
            wait = QUIET_SECS if heard.finals else deadline - loop.time()
            try:
                await asyncio.wait_for(heard.changed.wait(), max(0.0, min(wait, deadline - loop.time())))
            except TimeoutError:
                if heard.finals:
                    return  # quiet after the words, and no end-of-line mark from this service: the line is heard


async def _errors(heard: _Heard) -> None:
    while not heard.errors:
        heard.changed.clear()
        await heard.changed.wait()


def _model(recogniser: Any) -> str | None:
    settings = getattr(recogniser, "_settings", None)
    name = getattr(settings, "model", None) if settings is not None else None
    return name if isinstance(name, str) else getattr(recogniser, "model_name", None) or None
