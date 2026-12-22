"""Transcript replay on Pipecat: what the agent's own model decides, given the words that were heard.

The target returns a ``ReplayAgent``: the agent's model service and its starting context (system messages and tools).
The conversation up to the failure and the caller's next lines are added to that context, and the model takes one
step in a pipeline of three processors. Pipecat services hand every tool call to ``run_function_calls`` before they
end their reply; on this copy of the service that method only records the calls, so no tool code runs (ADR-03).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    FunctionCallFromLLM,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import LLMService

from voiceregress.schema.cases import (
    ArgumentSaidCheck,
    HeardCheck,
    HeardNumberCheck,
    NotSaidCheck,
    TestCase,
    ToolCall,
    ToolCalledCheck,
    ToolResult,
    Turn,
)
from voiceregress.schema.contracts import Observation, Target


@dataclass
class ReplayAgent:
    """What a Pipecat project's target returns: a new model service, and the context a call starts with."""

    llm: LLMService
    context: LLMContext


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _tools(context: LLMContext) -> dict[str, set[str]]:
    schemas = getattr(context.tools, "standard_tools", None) or []
    return {s.name: set(s.properties or {}) for s in schemas}


def _messages(case: TestCase) -> list[dict[str, Any]]:
    """The test's conversation in the OpenAI message format Pipecat's context uses."""
    messages: list[dict[str, Any]] = []
    for step in case.history:
        if isinstance(step, Turn):
            messages.append({"role": "user" if step.speaker == "caller" else "assistant", "content": step.text})
        elif isinstance(step, ToolCall):
            call = {
                "id": step.id,
                "type": "function",
                "function": {"name": step.name, "arguments": json.dumps(step.arguments)},
            }
            last = messages[-1] if messages else None
            if last is not None and last["role"] == "assistant" and "tool_calls" in last:
                last["tool_calls"].append(call)  # tool calls made together are one message
            else:
                messages.append({"role": "assistant", "tool_calls": [call]})
        elif isinstance(step, ToolResult):
            messages.append({"role": "tool", "tool_call_id": step.call_id, "content": step.content})
    messages += [{"role": "user", "content": line} for line in case.caller_lines]
    return messages


class _Errors(FrameProcessor):
    """Before the model: a model's errors travel upstream, so they are caught here."""

    def __init__(self) -> None:
        super().__init__()
        self.errors: list[str] = []
        self.done = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame) and direction == FrameDirection.UPSTREAM:
            self.errors.append(str(frame.error))
            self.done.set()
        await self.push_frame(frame, direction)


class _Reply(FrameProcessor):
    """After the model: its words, until the end of its reply."""

    def __init__(self, done: asyncio.Event) -> None:
        super().__init__()
        self.words: list[str] = []
        self.done = done

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMTextFrame):
            self.words.append(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            self.done.set()
        await self.push_frame(frame, direction)


class TranscriptDriver:
    def __init__(self, timeout: float = 45.0) -> None:
        self._timeout = timeout

    @property
    def mode(self) -> Literal["transcript", "audio"]:
        return "transcript"

    def blockers(self, case: TestCase, target: Target) -> list[str]:
        if case.mode != self.mode:
            return [f"{case.mode} replay is not supported by this driver"]
        try:
            agent = target(case.agent_inputs, case.started_at)
        except (Exception, SystemExit) as exc:
            return [f"the agent could not be built: {_reason(exc)}"]
        if not isinstance(agent, ReplayAgent):
            return [f"the target returned {type(agent).__name__}, not a voiceregress ReplayAgent"]
        if not isinstance(agent.llm, LLMService):
            return [f"the agent's model is {type(agent.llm).__name__}, not a Pipecat LLMService"]
        tools, found = _tools(agent.context), []
        # A check on a tool or an argument the agent lost would pass without testing anything.
        for expected in case.expect:
            if isinstance(expected, NotSaidCheck | HeardCheck | HeardNumberCheck):
                continue
            if expected.tool not in tools:
                found.append(f"the agent has no tool named {expected.tool}")
                continue
            named: set[str] = set()
            if isinstance(expected, ArgumentSaidCheck):
                named = {expected.argument}
            elif isinstance(expected, ToolCalledCheck):
                named = set(expected.arguments or {})
            found += [f"the tool {expected.tool} has no argument {a}" for a in sorted(named - tools[expected.tool])]
        return found

    async def run(self, case: TestCase, target: Target) -> Observation:
        try:
            agent = target(case.agent_inputs, case.started_at)
            asked: list[FunctionCallFromLLM] = []

            async def record(function_calls: Sequence[FunctionCallFromLLM]) -> None:
                asked.extend(function_calls)  # recorded, never run

            agent.llm.run_function_calls = record
            messages: list[Any] = [*agent.context.get_messages(), *_messages(case)]
            context = LLMContext(messages=messages, tools=agent.context.tools)
            errors = _Errors()
            reply = _Reply(errors.done)
            task = PipelineTask(Pipeline([errors, agent.llm, reply]))
            runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
            try:
                await task.queue_frame(LLMContextFrame(context=context))
                await asyncio.wait_for(errors.done.wait(), self._timeout)
            finally:
                await task.cancel()
                await asyncio.wait_for(runner, 10)
        except TimeoutError:
            return Observation(error=f"no answer from the model within {self._timeout:g} s")
        except Exception as exc:
            return Observation(error=_reason(exc))
        model = getattr(getattr(agent.llm, "_settings", None), "model", None)
        if errors.errors:
            return Observation(error="; ".join(errors.errors), model=model)
        calls = tuple(
            ToolCall(id=c.tool_call_id, name=c.function_name, arguments=dict(c.arguments or {})) for c in asked
        )
        return Observation(said="".join(reply.words).strip(), tool_calls=calls, model=model)
