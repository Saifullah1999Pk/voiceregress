"""Original-audio replay on LiveKit Agents: what the agent's recogniser hears in the caller's clip.

The target builds the recogniser exactly as the agent's calls use it. The clip goes in as 20 ms frames, then half a
second of silence so the recogniser ends the line; its final transcripts, joined, are what it heard. Nothing else of
the agent runs (ADR-08).
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
from array import array
from pathlib import Path
from typing import Any, Literal

from livekit import rtc
from livekit.agents import APIConnectOptions, stt, utils

from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation, Target
from voiceregress.store.audio import Audio, AudioError, read_wav

FRAME_MS = 20
TAIL_MS = 500


def _once(timeout: float) -> APIConnectOptions:
    """One try, waited for as long as the run waits. LiveKit 1.9.6 ends a stream's best-effort drain normally after
    ``final_response_timeout`` (10 s by default; 1.9.1 has a fixed 30 s instead), which would cut a slow recogniser's
    words short. Both also end it 3 s after a final transcript if none follows; no option changes it (research.md)."""
    options: dict[str, Any] = {"max_retry": 0, "timeout": timeout}  # retrying is run's decision
    if "final_response_timeout" in {field.name for field in dataclasses.fields(APIConnectOptions)}:
        options["final_response_timeout"] = timeout
    return APIConnectOptions(**options)


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _frames(audio: Audio) -> list[rtc.AudioFrame]:
    size = audio.rate * FRAME_MS // 1000
    samples = array("h", audio.samples)
    samples.extend([0] * (audio.rate * TAIL_MS // 1000))
    samples.extend([0] * (-len(samples) % size))
    return [
        rtc.AudioFrame(
            data=samples[i : i + size].tobytes(), sample_rate=audio.rate, num_channels=1, samples_per_channel=size
        )
        for i in range(0, len(samples), size)
    ]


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
        if not isinstance(recogniser, stt.STT):
            return [f"the recogniser target returned {type(recogniser).__name__}, not a LiveKit STT"]
        return []

    async def run(self, case: TestCase, target: Target) -> Observation:
        recogniser: Any = None
        try:
            frames = _frames(read_wav(self._clip(case)))
            async with utils.http_context.open():  # LiveKit's gateway takes its HTTP session from here
                recogniser = target(case.agent_inputs, case.started_at)
                try:
                    heard = await asyncio.wait_for(self._hear(recogniser, frames), self._timeout)
                finally:
                    await recogniser.aclose()
        except TimeoutError:
            return Observation(error=f"no answer from the recogniser within {self._timeout:g} s")
        except Exception as exc:
            return Observation(error=_reason(exc))
        if heard is None:  # LiveKit's gateway stream ends quietly when the recogniser never answers
            return Observation(error="the recogniser gave no final transcript")
        return Observation(heard=heard, model=getattr(recogniser, "model", None))

    async def _hear(self, recogniser: stt.STT[Any], frames: list[rtc.AudioFrame]) -> str | None:
        """The final transcripts, joined; None when no final transcript came at all (one with no words is "")."""
        once = _once(self._timeout)
        if not recogniser.capabilities.streaming:
            event = await recogniser.recognize(frames, conn_options=once)
            return event.alternatives[0].text.strip() if event.alternatives else ""
        stream = recogniser.stream(conn_options=once)
        try:
            for n, frame in enumerate(frames):
                stream.push_frame(frame)
                if n % 50 == 0:
                    await asyncio.sleep(0)
            stream.end_input()
            finals = [event async for event in stream if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT]
        finally:
            await stream.aclose()
        if not finals:
            return None
        return " ".join(text for e in finals if e.alternatives and (text := e.alternatives[0].text.strip()))
