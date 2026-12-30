"""Barge-in replay on LiveKit (Milestone 26, ADR-12): a test's clip into the agent's own session, at the speed of
speech, while the agent speaks (silence of the recorded length) when it spoke on the call. What the session heard is
its final transcripts of the caller. The session's model, voice and tools are never used: an agent of voiceregress's,
with none of its own, listens and never answers.

The session starts as the call was at the clip: when the agent had spoken earlier in the call, LiveKit's
echo-cancellation warm-up (it drops the caller's audio during the agent's first seconds of speech) is used up first."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from livekit import rtc
from livekit.agents import Agent, AgentSession, StopResponse, stt, utils
from livekit.agents.voice import io

from voiceregress.adapters.livekit.audio import FRAME_MS, _reason
from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation, Target
from voiceregress.store.audio import Audio, AudioError, read_wav

SETTLE_SECS = 0.8  # after the clip, for the session's last turn to end
QUIET_SECS = 0.5  # with nothing heard for this long and the caller silent, nothing more is coming
FINAL_WAIT_SECS = 3.0  # after the caller stopped with no final transcript since: a slow recogniser's final
AGENT_RATE = 24000  # the agent's silence; any rate does
WARM_MARGIN_SECS = 0.3  # past the warm-up's end, so it is surely over
FIRST_WORDS_SECS = 0.1  # the agent's first speech, to start LiveKit's warm-up clock


class _Listener(Agent):
    """Hears the caller and never answers: no model of its own (a session's realtime model is never opened), no
    voice, no tools or servers; each finished turn is stopped."""

    def __init__(self) -> None:
        super().__init__(instructions="Listen.", llm=None, tts=None, tools=[], mcp_servers=None)

    async def on_user_turn_completed(self, turn_ctx: Any, new_message: Any) -> None:
        raise StopResponse()

    async def llm_node(self, chat_ctx: Any, tools: Any, model_settings: Any) -> AsyncIterator[str]:
        """Nothing reaches a model, also from a reply LiveKit starts before the turn ends (preemptive)."""
        return
        yield


class _Clip(io.AudioInput):
    """Silence until ``begin``, then the clip, a frame every 20 ms, then silence: the session listens as on a call."""

    def __init__(self, audio: Audio) -> None:
        super().__init__(label="voiceregress clip")
        self._audio, self._n, self._waiting = audio, 0, 0
        self._size = audio.rate * FRAME_MS // 1000
        self._began: float | None = None
        self._first = 0.0
        self.reading = asyncio.Event()
        self.t0 = 0.0

    @property
    def seconds(self) -> float:
        return len(self._audio.samples) / self._audio.rate

    def begin(self) -> None:
        self._began = self.t0 = time.monotonic()

    async def __anext__(self) -> rtc.AudioFrame:
        if not self.reading.is_set():
            self._first = time.monotonic()
            self.reading.set()
        if self._began is None:  # silence, paced, until the clip begins
            await asyncio.sleep(max(0.0, self._first + self._waiting * FRAME_MS / 1000 - time.monotonic()))
            self._waiting += 1
            return rtc.AudioFrame(bytes(2 * self._size), self._audio.rate, 1, self._size)
        await asyncio.sleep(max(0.0, self._began + self._n * FRAME_MS / 1000 - time.monotonic()))
        lo = self._n * self._size
        chunk = self._audio.samples[lo : lo + self._size]
        data = chunk.tobytes() + bytes(2 * (self._size - len(chunk)))
        self._n += 1
        return rtc.AudioFrame(data, self._audio.rate, 1, self._size)


class _Silent(io.AudioOutput):
    """Plays the agent's audio nowhere, in real time; it can be cut, paused and resumed, as a room's output can (LiveKit
    resumes the agent after a false interruption only with an output that can pause)."""

    def __init__(self) -> None:
        super().__init__(label="voiceregress silence", capabilities=io.AudioOutputCapabilities(pause=True))
        self._pushed = 0.0
        self._cut = asyncio.Event()
        self._paused = False
        self._playing: asyncio.Task[None] | None = None

    async def capture_frame(self, frame: rtc.AudioFrame) -> None:
        await super().capture_frame(frame)
        if not self._pushed:
            self.on_playback_started(created_at=time.time())
        self._pushed += frame.duration

    def flush(self) -> None:
        super().flush()
        if self._pushed:
            self._cut.clear()
            pushed, self._pushed = self._pushed, 0.0
            self._playing = asyncio.ensure_future(self._play(pushed))

    def clear_buffer(self) -> None:
        self._cut.set()

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    async def _play(self, seconds: float) -> None:
        played, last = 0.0, time.monotonic()
        while played < seconds and not self._cut.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._cut.wait(), min(0.02, seconds - played))
            now = time.monotonic()
            if not self._paused:
                played += now - last
            last = now
        self.on_playback_finished(playback_position=min(played, seconds), interrupted=played < seconds)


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
        if getattr(session, "_started", False):
            return ["the session target returned a session already started: build a new one on each call"]
        if session.stt is None:
            return ["the session has no recogniser (AgentSession.stt)"]
        return []

    async def run(self, case: TestCase, target: Target) -> Observation:
        session: Any = None
        async with utils.http_context.open():  # LiveKit's gateway takes its HTTP session from here
            try:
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
        # the caller is speaking; its stretches of speech that ended, and the finals heard; when it last stopped; when
        # anything was last heard of it
        state: dict[str, Any] = {"speaking": False, "ended": 0, "finals": 0, "stopped": None, "last": time.monotonic()}

        def transcribed(ev: Any) -> None:
            state["last"] = time.monotonic()
            if ev.is_final:
                pending.clear()
                state["finals"] += 1
                if ev.transcript.strip():
                    finals.append(ev.transcript.strip())
            elif ev.transcript.strip():
                pending[:] = [ev.transcript]

        def failed(ev: Any) -> None:
            if getattr(ev.error, "recoverable", False) is False:
                who = "the recogniser" if isinstance(ev.source, stt.STT) else "the session"
                errors.append(f"{who}: {_reason(getattr(ev.error, 'error', None) or ev.error)}")

        def caller(ev: Any) -> None:
            state["last"] = time.monotonic()
            was, state["speaking"] = state["speaking"], ev.new_state == "speaking"
            if was and not state["speaking"]:
                state["ended"] += 1
                state["stopped"] = time.monotonic()

        session.on("user_input_transcribed", transcribed)
        session.on("error", failed)
        session.on("user_state_changed", caller)
        clip = _Clip(read_wav(self._clip(case)))
        session.input.audio = clip
        session.output.audio = _Silent()
        await session.start(_Listener())
        await clip.reading.wait()
        warm = getattr(session.options, "aec_warmup_duration", None)
        before = case.agent_first_spoke_before_ms
        if before is not None and warm:
            # LiveKit's warm-up clock started at the agent's first speech, this long before the clip: start it the
            # same way (a moment of the agent speaking), and begin the clip as long after (or once it is over)
            began = asyncio.Event()

            def speaking(ev: Any) -> None:
                if ev.new_state == "speaking":
                    began.set()

            session.on("agent_state_changed", speaking)
            handle = session.say("(earlier in the call)", audio=_silence(FIRST_WORDS_SECS), add_to_chat_ctx=False)
            try:
                await asyncio.wait_for(began.wait(), self._timeout)
            except TimeoutError:
                return Observation(
                    error=f"the session: the agent did not start speaking within {self._timeout:g} s (for the "
                    "echo-cancellation warm-up); is its audio output on?",
                    model=_model(session),
                )
            started = time.monotonic()
            await handle.wait_for_playout()
            if handle.interrupted:
                return Observation(
                    error="the session: the agent's first speech (for the echo-cancellation warm-up) was cut short",
                    model=_model(session),
                )
            wait = min(before / 1000, warm + WARM_MARGIN_SECS)
            await asyncio.sleep(max(0.0, started + wait - time.monotonic()))
        clip.begin()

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
                now = time.monotonic()
                unheard = state["finals"] < state["ended"]  # a stretch of speech with no final yet: one may be coming
                waiting = unheard and state["stopped"] is not None and now - state["stopped"] < FINAL_WAIT_SECS
                quiet = now - state["last"] >= QUIET_SECS
                if now >= settled and quiet and not pending and not state["speaking"] and not waiting:
                    return Observation(heard=" ".join(finals), model=_model(session))  # nothing more is coming
                await asyncio.sleep(0.05)
            if errors:
                return Observation(error=errors[0], model=_model(session))
            if pending:
                return Observation(
                    error=f"no final transcript within {self._timeout:g} s after the clip "
                    f"(heard so far: {pending[0]!r})",
                    model=_model(session),
                )
            return Observation(
                error=f"the caller was still speaking {self._timeout:g} s after the clip", model=_model(session)
            )
        finally:
            for task in spoken:
                task.cancel()
            await asyncio.gather(*spoken, return_exceptions=True)


def _model(session: Any) -> str | None:
    recogniser = getattr(session, "stt", None)
    model = getattr(recogniser, "model", None)
    return model if isinstance(model, str) and model else None
