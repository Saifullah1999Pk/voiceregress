"""Barge-in replay on LiveKit (Milestone 26, ADR-12): a test's clip into the agent's own session, at the speed of
speech, while the agent speaks (silence of the recorded length) when it spoke on the call. What the session heard is
its final transcripts of the caller. The session's model, voice and tools are never used: an agent of voiceregress's
listens and never answers."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from livekit import rtc
from livekit.agents import Agent, AgentSession, StopResponse, utils
from livekit.agents.voice import io

from voiceregress.adapters.livekit.audio import FRAME_MS, _reason
from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation, Target
from voiceregress.store.audio import Audio, AudioError, read_wav

SETTLE_SECS = 0.8  # after the clip, for the session's last turn to end
AGENT_RATE = 24000  # the agent's silence; any rate does


class _Listener(Agent):
    """Hears the caller and never answers: no model is asked, nothing is said but the recorded agent's silence."""

    def __init__(self) -> None:
        super().__init__(instructions="Listen.")

    async def on_user_turn_completed(self, turn_ctx: Any, new_message: Any) -> None:
        raise StopResponse()

    async def llm_node(self, chat_ctx: Any, tools: Any, model_settings: Any) -> AsyncIterator[str]:
        """Nothing reaches the model, also from a reply LiveKit starts before the turn ends (preemptive)."""
        return
        yield


class _Clip(io.AudioInput):
    """The clip, a frame every 20 ms from its first read, then silence: the session listens as on a call."""

    def __init__(self, audio: Audio) -> None:
        super().__init__(label="voiceregress clip")
        self._audio, self._n = audio, 0
        self._size = audio.rate * FRAME_MS // 1000
        self.started = asyncio.Event()
        self.t0 = 0.0

    @property
    def seconds(self) -> float:
        return len(self._audio.samples) / self._audio.rate

    async def __anext__(self) -> rtc.AudioFrame:
        if not self.started.is_set():
            self.t0 = time.monotonic()
            self.started.set()
        await asyncio.sleep(max(0.0, self.t0 + self._n * FRAME_MS / 1000 - time.monotonic()))
        lo = self._n * self._size
        chunk = self._audio.samples[lo : lo + self._size]
        data = chunk.tobytes() + bytes(2 * (self._size - len(chunk)))
        self._n += 1
        return rtc.AudioFrame(data, self._audio.rate, 1, self._size)


class _Silent(io.AudioOutput):
    """Plays the agent's audio nowhere, in real time, and says when it was cut, as a room's output does."""

    def __init__(self) -> None:
        super().__init__(label="voiceregress silence", capabilities=io.AudioOutputCapabilities(pause=False))
        self._pushed, self._began = 0.0, 0.0
        self._cut = asyncio.Event()
        self._playing: asyncio.Task[None] | None = None

    async def capture_frame(self, frame: rtc.AudioFrame) -> None:
        await super().capture_frame(frame)
        if not self._pushed:
            self._began = time.monotonic()
            self.on_playback_started(created_at=time.time())
        self._pushed += frame.duration

    def flush(self) -> None:
        super().flush()
        if self._pushed:
            self._cut.clear()
            self._playing = asyncio.ensure_future(self._play())

    def clear_buffer(self) -> None:
        if self._pushed:
            self._cut.set()

    async def _play(self) -> None:
        left = self._pushed - (time.monotonic() - self._began)
        try:
            await asyncio.wait_for(self._cut.wait(), max(0.0, left))
            cut = True
        except TimeoutError:
            cut = False
        played = min(self._pushed, time.monotonic() - self._began)
        self._pushed = 0.0
        self.on_playback_finished(playback_position=played, interrupted=cut)


async def _silence(seconds: float) -> AsyncIterator[rtc.AudioFrame]:
    size = AGENT_RATE * FRAME_MS // 1000
    for _ in range(max(1, round(seconds * 1000 / FRAME_MS))):
        yield rtc.AudioFrame(bytes(2 * size), AGENT_RATE, 1, size)


class SessionDriver:
    def __init__(self, folders: dict[str, Path], timeout: float = 45.0) -> None:
        self._folders, self._timeout = folders, timeout

    @property
    def mode(self) -> Literal["barge_in"]:
        return "barge_in"

    def _clip(self, case: TestCase) -> Path:
        assert case.clip is not None  # the schema requires it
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
            session = target(case.agent_inputs, case.started_at)
        except AudioError as exc:
            return [str(exc)]
        except (Exception, SystemExit) as exc:
            return [f"the session could not be built: {_reason(exc)}"]
        if not isinstance(session, AgentSession):
            return [f"the session target returned {type(session).__name__}, not a LiveKit AgentSession"]
        if session.stt is None:
            return ["the session has no recogniser (AgentSession.stt)"]
        return []

    async def run(self, case: TestCase, target: Target) -> Observation:
        session: Any = None
        try:
            async with utils.http_context.open():  # LiveKit's gateway takes its HTTP session from here
                session = target(case.agent_inputs, case.started_at)
                return await self._replay(case, session)
        except (Exception, SystemExit) as exc:
            return Observation(error=f"the session: {_reason(exc)}", model=_model(session))
        finally:
            if session is not None:
                with contextlib.suppress(Exception):
                    await session.aclose()

    async def _replay(self, case: TestCase, session: Any) -> Observation:
        finals: list[str] = []
        pending: list[str] = []  # words heard but not yet final
        errors: list[str] = []
        speaking = {"caller": False}

        def transcribed(ev: Any) -> None:
            if ev.is_final:
                pending.clear()
                if ev.transcript.strip():
                    finals.append(ev.transcript.strip())
            else:
                pending[:] = [ev.transcript]

        def failed(ev: Any) -> None:
            if getattr(ev.error, "recoverable", False) is False:
                errors.append(f"the recogniser: {_reason(getattr(ev.error, 'error', None) or ev.error)}")

        session.on("user_input_transcribed", transcribed)
        session.on("error", failed)
        session.on("user_state_changed", lambda ev: speaking.update(caller=ev.new_state == "speaking"))
        clip = _Clip(read_wav(self._clip(case)))
        session.input.audio = clip
        session.output.audio = _Silent()
        await session.start(_Listener())
        await clip.started.wait()

        async def speak(begin: float, seconds: float) -> None:
            await asyncio.sleep(max(0.0, clip.t0 + begin - time.monotonic()))
            session.say("(the agent, as recorded)", audio=_silence(seconds), add_to_chat_ctx=False)

        spoken = [
            asyncio.ensure_future(speak(span.from_ms / 1000, (span.to_ms - span.from_ms) / 1000))
            for span in case.agent_speech or []
        ]
        try:
            await asyncio.sleep(max(0.0, clip.t0 + clip.seconds - time.monotonic()))
            deadline = time.monotonic() + self._timeout
            settled = time.monotonic() + SETTLE_SECS
            while time.monotonic() < deadline:
                if errors:
                    return Observation(error=errors[0], model=_model(session))
                if time.monotonic() >= settled and not pending and not speaking["caller"]:
                    return Observation(heard=" ".join(finals), model=_model(session))
                await asyncio.sleep(0.05)
            if errors:
                return Observation(error=errors[0], model=_model(session))
            return Observation(
                error=f"no final transcript within {self._timeout:g} s after the clip (heard so far: {pending[0]!r})"
                if pending
                else f"the caller's turn did not end within {self._timeout:g} s after the clip",
                model=_model(session),
            )
        finally:
            for task in spoken:
                task.cancel()


def _model(session: Any) -> str | None:
    recogniser = getattr(session, "stt", None)
    model = getattr(recogniser, "model", None)
    return model if isinstance(model, str) and model else None
