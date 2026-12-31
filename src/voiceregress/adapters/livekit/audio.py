"""Original-audio replay on LiveKit Agents: what the agent's recogniser hears in the caller's clip.

The target builds the recogniser exactly as the agent's calls use it. The clip goes in as 20 ms frames, then half a
second of silence so the recogniser ends the line; its final transcripts, joined, are what it heard. Nothing else of
the agent runs (ADR-08). The frames go in at the speed the clip was spoken, as on a call: LiveKit's gateway client
ends a stream 3 s after the last final once the input has ended, so a clip pushed at once lost the later lines of a
recogniser that transcribes at the speed of speech (Milestone 11).
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import time
from array import array
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any, Literal, TypeVar

from livekit import rtc
from livekit.agents import APIConnectOptions, stt, utils

from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation, Target
from voiceregress.store.audio import Audio, AudioError, read_wav

_T = TypeVar("_T")

FRAME_MS = 20
TAIL_MS = 500
GRACE_SECS = 0.5  # for the listener, after a frame failed


def _once(timeout: float) -> APIConnectOptions:
    """One try, waited for as long as the run waits. LiveKit 1.9.6 ends a stream's best-effort drain normally after
    ``final_response_timeout`` (10 s by default; the option came in 1.9.2, and 1.9.1 has a fixed 30 s instead), which
    would cut a slow recogniser's words short. Both also end it 3 s after a final transcript if none follows; no option
    changes it (research.md)."""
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


async def _stopped(task: asyncio.Future[Any]) -> None:
    """Cancel ``task`` and wait for it to end; its own error or cancellation is not the caller's, but the caller's
    own cancellation still is."""
    if task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling():
            raise
    except Exception:
        pass


class AudioDriver:
    """``folders`` says where each test's file is: a clip's path is relative to it."""

    def __init__(
        self,
        folders: dict[str, Path],
        timeout: float = 30.0,
        *,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._folders = folders
        self._timeout = timeout  # for the answer, after the clip has played
        self._clock, self._sleep = clock, sleep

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
        streaming = True
        try:
            frames = _frames(read_wav(self._clip(case)))
            playing = len(frames) * FRAME_MS / 1000
            async with utils.http_context.open():  # LiveKit's gateway takes its HTTP session from here
                recogniser = target(case.agent_inputs, case.started_at)
                streaming = recogniser.capabilities.streaming  # one that does not stream gets the clip at once
                try:
                    heard = await self._within(
                        self._hear(recogniser, frames), self._timeout + (playing if streaming else 0)
                    )
                finally:
                    await recogniser.aclose()
        except TimeoutError:
            after = " of the clip's end" if streaming else ""
            return Observation(error=f"no answer from the recogniser within {self._timeout:g} s{after}")
        except Exception as exc:
            return Observation(error=_reason(exc))
        if heard is None:  # LiveKit's gateway stream ends quietly when the recogniser never answers
            return Observation(error="the recogniser gave no final transcript")
        return Observation(heard=heard, model=getattr(recogniser, "model", None))

    async def _within(self, work: Coroutine[Any, Any, _T], limit: float) -> _T:
        """``work``'s result, or TimeoutError after ``limit`` seconds on the driver's own clock."""
        task = asyncio.ensure_future(work)
        watchdog = asyncio.ensure_future(self._sleep(limit))
        try:
            await asyncio.wait({task, watchdog}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            timed_out = watchdog.done() and not task.done()
            watchdog.cancel()
            await _stopped(task)
        if timed_out:
            raise TimeoutError
        return task.result()

    async def _hear(self, recogniser: stt.STT[Any], frames: list[rtc.AudioFrame]) -> str | None:
        """The final transcripts, joined; None when no final transcript came at all (one with no words is "")."""
        once = _once(self._timeout)
        if not recogniser.capabilities.streaming:
            event = await recogniser.recognize(frames, conn_options=once)
            return event.alternatives[0].text.strip() if event.alternatives else ""
        stream = recogniser.stream(conn_options=once)

        async def play() -> None:
            start = self._clock()
            for n, frame in enumerate(frames):  # each frame when its time comes, so the delays do not add up
                while (wait := start + n * FRAME_MS / 1000 - self._clock()) > 0:  # a sleep can end early
                    await self._sleep(wait)
                stream.push_frame(frame)
            stream.end_input()

        async def listen() -> list[stt.SpeechEvent]:
            return [event async for event in stream if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT]

        # It listens while the clip plays: a recogniser or a frame that fails stops the run then, not after the clip.
        player, listener = asyncio.ensure_future(play()), asyncio.ensure_future(listen())
        try:
            await asyncio.wait({player, listener}, return_when=asyncio.FIRST_COMPLETED)
            if player.done() and player.exception() is not None and not listener.done():
                # A frame that hit a stream the recogniser had just closed: let the listener see how it ended.
                grace = asyncio.ensure_future(self._sleep(GRACE_SECS))
                await asyncio.wait({listener, grace}, return_when=asyncio.FIRST_COMPLETED)
                grace.cancel()
            if listener.done():
                listener.result()  # the recogniser's own error comes first
                if not player.done() or player.exception() is not None:  # a frame may have hit the closed stream
                    # It ended normally, the clip still playing: what it heard so far is not what the clip says.
                    raise RuntimeError("the recogniser stopped listening before the clip ended")
            player.result()  # a frame that could not go in
            finals = await listener
        finally:
            try:
                await _stopped(player)
                await _stopped(listener)
            finally:
                await stream.aclose()
        if not finals:
            return None
        return " ".join(text for e in finals if e.alternatives and (text := e.alternatives[0].text.strip()))
