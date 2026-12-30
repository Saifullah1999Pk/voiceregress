"""Barge-in replay on Pipecat (Milestone 29, ADR-12): a test's clip through the agent's own recogniser and user
aggregator, at the speed of speech, while the agent speaks when it spoke on the call. What was heard is the caller's
messages the aggregator wrote to its conversation: words its mute strategies dropped while the agent spoke are lost
again. No model, voice or tool of the agent's is used.

The ``session`` target returns the call's processors from after the input transport up to its user aggregator, in
order: ``[stt, pair.user()]``, or with whatever the call had between them. The replay puts the clip in front of them,
and behind them the agent, which sends back the frames Pipecat's output transport sends while it speaks, at the
recorded times. When the agent had spoken before the clip, it speaks a moment first: Pipecat's mute strategies keep a
state (the agent's first speech done), not a clock. The tools' runs in the clip are announced and answered at their
times too, so a mute during tool calls is as it was (Milestone 31)."""

from __future__ import annotations

import asyncio
import hashlib
import time
from pathlib import Path
from typing import Any, Literal

from pipecat.frames.frames import (
    BotSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    Frame,
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    StartFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_response_universal import LLMUserAggregator
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.stt_service import STTService

from voiceregress.adapters.pipecat.audio import FRAME_MS, STOP_SECS, _model, _reason
from voiceregress.schema.cases import TestCase
from voiceregress.schema.contracts import Observation, Target
from voiceregress.store.audio import Audio, AudioError, read_wav

SETTLE_SECS = 0.8  # after the clip, for the caller's last turn to end
QUIET_SECS = 0.5  # with no turn open and nothing happening for this long, nothing more is coming
FINAL_WAIT_SECS = 3.0  # after the caller's speech stopped with no transcript since: a slow recogniser's
SPEAKING_EVERY_SECS = 0.2  # Pipecat's output transport says the agent is still speaking this often
FIRST_WORDS_SECS = 0.1  # the agent's speech earlier in the call
BEFORE_GAP_SECS = 0.3  # between it and the clip


class _Run:
    """What the replay has seen: errors, the caller's turn, and when anything last happened."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.turn_open = False
        self.last = time.monotonic()
        self.stopped: float | None = None  # the caller's speech last stopped with no transcript since
        self.started = asyncio.Event()

    def fail(self, error: str) -> None:
        if (text := error[:300]) not in self.errors:  # a failing service may repeat it on every frame
            self.errors.append(text)

    def note(self) -> None:
        self.last = time.monotonic()


class _Clip(FrameProcessor):
    """First: silence, paced as a call's audio, until ``begin``; then the clip; then silence until the run ends. Errors
    that travel upstream end here."""

    def __init__(self, audio: Audio, run: _Run) -> None:
        super().__init__()
        self._audio, self._run = audio, run
        self._size = audio.rate * FRAME_MS // 1000
        self._began: float | None = None
        self._task: asyncio.Task[None] | None = None
        self.t0 = 0.0

    @property
    def seconds(self) -> float:
        return len(self._audio.samples) / self._audio.rate

    def begin(self) -> None:
        self._began = self.t0 = time.monotonic()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame) and direction == FrameDirection.UPSTREAM:
            self._run.fail(str(frame.error))
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self._task = self.create_task(self._play())
            self._run.started.set()

    async def stop(self) -> None:
        """The run is over: no more audio."""
        if self._task is not None:
            task, self._task = self._task, None
            await self.cancel_task(task)

    async def _play(self) -> None:
        silence = bytes(2 * self._size)
        first, n, playing = time.monotonic(), 0, False
        while True:  # paced from when each stretch began, so the frames keep to the speed of speech
            if self._began is None:
                await asyncio.sleep(max(0.0, first + n * FRAME_MS / 1000 - time.monotonic()))
                n += 1
                data = silence
            else:
                if not playing:  # the clip's frames are counted from its own start
                    first, n, playing = self._began, 0, True
                await asyncio.sleep(max(0.0, first + n * FRAME_MS / 1000 - time.monotonic()))
                lo = n * self._size
                chunk = self._audio.samples[lo : lo + self._size]
                data = chunk.tobytes() + bytes(2 * (self._size - len(chunk)))
                n += 1
            await self.push_frame(InputAudioRawFrame(audio=data, sample_rate=self._audio.rate, num_channels=1))


class _Watch(FrameProcessor):
    """Just before the user aggregator: the recogniser's words and the voice-activity frames (the aggregator's, sent
    back, or a detector's in front of the recogniser): one that transcribes when the speech stops is still working
    until its words come."""

    def __init__(self, run: _Run) -> None:
        super().__init__()
        self._run = run

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame | InterimTranscriptionFrame):
            self._run.note()
            if isinstance(frame, TranscriptionFrame):
                self._run.stopped = None
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            self._run.note()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self._run.note()
            self._run.stopped = time.monotonic()
        await self.push_frame(frame, direction)


class _Agent(FrameProcessor):
    """After the user aggregator, where the agent's output transport is on a call: says when the agent speaks."""

    def __init__(self) -> None:
        super().__init__()
        self.ready = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self.ready.set()

    async def _say(self, frame_type: type[Frame]) -> None:
        """Upstream, as the output transport sends it to the processors before it (its downstream copy goes on past
        the transport, where none of the replay's processors are)."""
        await self.push_frame(frame_type(), FrameDirection.UPSTREAM)

    async def speak(self, stretches: list[tuple[float, float]]) -> None:
        """Speaks each stretch, (start, end) on the clock of ``time.monotonic``, in order from one task, so each ends
        before the next begins; stretches that touch or overlap are one."""
        merged: list[list[float]] = []
        for begin, end in sorted(stretches):
            if merged and begin <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([begin, end])
        for begin, end in merged:
            await asyncio.sleep(max(0.0, begin - time.monotonic()))
            await self._say(BotStartedSpeakingFrame)
            try:
                while time.monotonic() < end:
                    await self._say(BotSpeakingFrame)
                    await asyncio.sleep(max(0.0, min(SPEAKING_EVERY_SECS, end - time.monotonic())))
            finally:
                await self._say(BotStoppedSpeakingFrame)


async def _tool_run(agent: _Agent, n: int, begin: float, end: float) -> None:
    """A tool's run, as the model's service announces it and gives its result (Milestone 31): a mute during tool calls
    follows them. Upstream, where they reach the user aggregator on a call."""
    call_id = f"voiceregress-run-{n}"
    await asyncio.sleep(max(0.0, begin - time.monotonic()))
    call = FunctionCallFromLLM(function_name="(as recorded)", tool_call_id=call_id, arguments={}, context=None)
    await agent.push_frame(FunctionCallsStartedFrame(function_calls=[call]), FrameDirection.UPSTREAM)
    try:
        await asyncio.sleep(max(0.0, end - time.monotonic()))
    finally:
        result = FunctionCallResultFrame(function_name="(as recorded)", tool_call_id=call_id, arguments={}, result=None)
        await agent.push_frame(result, FrameDirection.UPSTREAM)


class _Last(FrameProcessor):
    """Last: the caller's turns as the aggregator announces them, and errors that travel downstream."""

    def __init__(self, run: _Run) -> None:
        super().__init__()
        self._run = run

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame):
            self._run.fail(str(frame.error))
        elif isinstance(frame, UserStartedSpeakingFrame):
            self._run.turn_open = True
            self._run.note()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self._run.turn_open = False
            self._run.note()
        await self.push_frame(frame, direction)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _callers(aggregator: LLMUserAggregator, skip: int) -> list[str]:
    """The caller's messages written since the first ``skip`` messages."""
    messages = list(aggregator.context.get_messages())[skip:]
    said = [_text(m.get("content")).strip() for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    return [s for s in said if s]


def _problem(processors: Any) -> str | None:
    if not isinstance(processors, list | tuple):
        return (
            f"the session target returned {type(processors).__name__}: on Pipecat it returns a list of the call's "
            "processors, from the recogniser to the user aggregator, such as [stt, pair.user()]"
        )
    if not any(isinstance(p, STTService) for p in processors):
        return "the session target's processors have no recogniser (a Pipecat STT service)"
    if not processors or not isinstance(processors[-1], LLMUserAggregator):
        return "the session target's processors must end with the call's user aggregator (pair.user())"
    if not all(isinstance(p, FrameProcessor) for p in processors):
        return "the session target returned something that is not a Pipecat processor"
    return None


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
            processors = target(case.agent_inputs, case.started_at)
        except AudioError as exc:
            return [str(exc)]
        except (Exception, SystemExit) as exc:
            return [f"the session's processors could not be built: {_reason(exc)}"]
        problem = _problem(processors)
        return [problem] if problem else []

    async def run(self, case: TestCase, target: Target) -> Observation:
        model = None
        try:
            audio = read_wav(self._clip(case))
            processors = list(target(case.agent_inputs, case.started_at))
            if problem := _problem(processors):
                return Observation(error=problem)
            model = next((_model(p) for p in processors if isinstance(p, STTService)), None)
            aggregator = processors[-1]
            skip = len(aggregator.context.get_messages())  # the conversation as the function built it
            run = _Run()
            clip, agent = _Clip(audio, run), _Agent()
            steps = [clip, *processors[:-1], _Watch(run), aggregator, agent, _Last(run)]
            task = PipelineTask(Pipeline(steps), params=PipelineParams(audio_in_sample_rate=audio.rate))
            runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
            try:
                error = await self._replay(case, run, clip, agent, runner)
                heard = " ".join(_callers(aggregator, skip))  # before the cancel, which writes a turn left open
            finally:
                await clip.stop()
                if not runner.done():
                    await task.cancel()
                done, _ = await asyncio.wait({runner}, timeout=STOP_SECS)
        except Exception as exc:
            return Observation(error=f"the session: {_reason(exc)}", model=model)
        if run.errors:
            return Observation(error="; ".join(run.errors), model=model)
        if runner.done() and not runner.cancelled() and (failure := runner.exception()) is not None:
            return Observation(error=_reason(failure), model=model)
        if error:
            return Observation(error=error, model=model)
        if not done:
            return Observation(error=f"the replay's pipeline did not stop within {STOP_SECS:g} s", model=model)
        return Observation(heard=heard, model=model)

    async def _replay(
        self, case: TestCase, run: _Run, clip: _Clip, agent: _Agent, runner: asyncio.Task[Any]
    ) -> str | None:
        """Plays the clip with the agent speaking; an error, or None once nothing more is coming."""
        started = asyncio.ensure_future(asyncio.gather(run.started.wait(), agent.ready.wait()))
        await asyncio.wait({started, runner}, timeout=self._timeout, return_when=asyncio.FIRST_COMPLETED)
        if not started.done():
            started.cancel()
            return None if run.errors or runner.done() else f"the pipeline did not start within {self._timeout:g} s"
        if case.agent_first_spoke_before_ms is not None:  # the agent's speech earlier in the call
            now = time.monotonic()
            await agent.speak([(now, now + FIRST_WORDS_SECS)])
            await asyncio.sleep(BEFORE_GAP_SECS)
        clip.begin()
        spans = [(clip.t0 + s.from_ms / 1000, clip.t0 + s.to_ms / 1000) for s in case.agent_speech or []]
        spoken = [asyncio.ensure_future(agent.speak(spans))]
        spoken += [
            asyncio.ensure_future(_tool_run(agent, n, clip.t0 + r.from_ms / 1000, clip.t0 + r.to_ms / 1000))
            for n, r in enumerate(case.tool_runs or [])
        ]
        try:
            end = clip.t0 + clip.seconds
            while time.monotonic() < end and not run.errors and not runner.done():
                await asyncio.sleep(0.05)
            deadline, settled = end + self._timeout, end + SETTLE_SECS
            while not run.errors and not runner.done():
                now = time.monotonic()
                waiting = run.stopped is not None and now - run.stopped < FINAL_WAIT_SECS
                if now >= settled and now - run.last >= QUIET_SECS and not run.turn_open and not waiting:
                    return None  # nothing more is coming
                if now >= deadline:
                    return f"the caller's turn was still open {self._timeout:g} s after the clip"
                await asyncio.sleep(0.05)
            return None
        finally:
            for task in spoken:
                task.cancel()
            await asyncio.gather(*spoken, return_exceptions=True)
