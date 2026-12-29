"""Transcript replay on Pipecat: what the agent's own model decides, given the words that were heard.

The target returns a ``ReplayAgent``: the agent's model service and its starting context (system messages and tools).
The conversation up to the failure and the caller's next lines are added to that context, and the model takes one
step in a pipeline of three processors. Pipecat services hand every tool call to ``run_function_calls`` before they
end their reply; on this copy of the service that method only records the calls, and so do the two later steps an
extension's calls take in Pipecat 1.19, so no tool code runs (ADR-03).
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from loguru import logger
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
from pipecat.processors.aggregators.llm_context import LLMContext, LLMSpecificMessage
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import LLMService

from voiceregress.schema.cases import (
    ArgumentSaidCheck,
    HeardCheck,
    HeardNumberCheck,
    Note,
    NotSaidCheck,
    TestCase,
    ToolCall,
    ToolCalledCheck,
    ToolResult,
    Turn,
    replay_steps,
)
from voiceregress.schema.contracts import Observation, Target


@dataclass
class ReplayAgent:
    """What a Pipecat project's target returns: a new model service, and the context a call starts with."""

    llm: LLMService
    context: LLMContext


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


def _tools(context: LLMContext) -> dict[str, set[str]]:
    schemas = getattr(context.tools, "standard_tools", None) or []
    return {s.name: set(s.properties or {}) for s in schemas}


def _messages(case: TestCase) -> list[dict[str, Any]]:
    """The test's conversation in the OpenAI message format Pipecat's context uses, as it holds a batch of tool calls:
    one assistant message per call, each followed by its result. Pipecat's Gemini adapter merges them itself, and puts
    a thought signature only on the last part of a model message, so a batch in one message lost all but the last."""
    messages: list[dict[str, Any]] = []
    for step in replay_steps(case):
        if isinstance(step, Turn):
            messages.append({"role": "user" if step.speaker == "caller" else "assistant", "content": step.text})
        elif isinstance(step, Note):
            messages.append({"role": step.role, "content": step.text})
        elif isinstance(step, ToolCall):
            call = {
                "id": step.id,
                "type": "function",
                "function": {"name": step.name, "arguments": json.dumps(step.arguments)},
            }
            messages.append({"role": "assistant", "tool_calls": [call]})
        elif isinstance(step, ToolResult):
            result = {"role": "tool", "tool_call_id": step.call_id, "content": step.content}
            messages.insert(_after_its_call(messages, step.call_id), result)
    return messages


def _after_its_call(messages: list[dict[str, Any]], call_id: str) -> int:
    """Where a result goes: right after its call, if the call is in the batch of calls and results just before it;
    otherwise at the end (nothing the agent said is moved)."""
    at = len(messages)
    while at > 0 and (messages[at - 1]["role"] == "tool" or "tool_calls" in messages[at - 1]):
        at -= 1
        if any(c["id"] == call_id for c in messages[at].get("tool_calls", [])):
            return at + 1
    return len(messages)


def _speaks_gemini(llm: Any) -> bool:
    """Signatures are Google's: another model's adapter would log each one as incompatible."""
    try:
        return "Gemini" in type(llm.get_llm_adapter()).__name__
    except Exception:
        return False


def _signatures(case: TestCase) -> list[LLMSpecificMessage]:
    """The steps' recorded Gemini thought signatures, as Pipecat's Gemini adapter takes them: it puts each back on what
    its bookmark names (a tool call's id, or a reply's text), on the last part of a model message, which is why each
    call is a message of its own (``_messages``). Without them Gemini is in another state (ADR-10)."""
    found = []
    for step in replay_steps(case):
        if not isinstance(step, Turn | ToolCall) or not step.signature:
            continue
        signature = base64.b64decode(step.signature)  # the schema checked it is base64
        bookmark = {"function_call": step.id} if isinstance(step, ToolCall) else {"text": step.text}
        message = {"type": "thought_signature", "signature": signature, "bookmark": bookmark}
        found.append(LLMSpecificMessage(llm="google", message=message))
    return found


class _Errors(FrameProcessor):
    """Before the model: a model's errors travel upstream, so they are caught here."""

    def __init__(self) -> None:
        super().__init__()
        self.errors: list[str] = []
        self.done = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame) and direction == FrameDirection.UPSTREAM:
            self.errors.append(str(frame.error)[:300])
            self.done.set()
        await self.push_frame(frame, direction)


class _Reply(FrameProcessor):
    """After the model: its words, until the end of its reply."""

    def __init__(self, done: asyncio.Event, errors: list[str]) -> None:
        super().__init__()
        self.words: list[str] = []
        self.done = done
        self.errors = errors

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame):  # no service sends errors downstream today; one that did is still an error
            self.errors.append(str(frame.error)[:300])
            self.done.set()
        elif isinstance(frame, LLMTextFrame):
            self.words.append(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            self.done.set()
        await self.push_frame(frame, direction)


# How Pipecat says it dropped a tool call whose arguments were not valid JSON: its OpenAI base (24 services) and its AWS
# Bedrock service only log it, so a replay would see no call, and a tool_not_called test would pass (Milestone 15).
_DROPPED = re.compile(r"Failed to parse (?:function call|tool) arguments: (?P<arguments>.*)", re.DOTALL)
_SHOWN = 80  # characters of the dropped arguments shown in the reason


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
        """The replay, with what Pipecat logged about it: each task the replay starts carries its id (a context
        variable), so a replay running at the same time logs under another."""
        replay, dropped = uuid.uuid4().hex, []

        def ours(record: Any) -> bool:
            return bool(
                record["extra"].get("voiceregress_replay") == replay
                and record["name"].startswith("pipecat.services")
                and _DROPPED.search(record["message"])
            )

        sink = logger.add(lambda message: dropped.append(message.record["message"]), level="WARNING", filter=ours)
        try:
            with logger.contextualize(voiceregress_replay=replay):
                seen = await self._replay(case, target)
        finally:
            logger.remove(sink)
        if not dropped:
            return seen
        match = _DROPPED.search(dropped[0])
        shown = match["arguments"] if match else ""
        shown = shown if len(shown) <= _SHOWN else shown[:_SHOWN] + "..."
        return Observation(
            error=f"the model asked for a tool call whose arguments were not valid JSON ({shown}); Pipecat dropped it",
            model=seen.model,
        )

    async def _replay(self, case: TestCase, target: Target) -> Observation:
        try:
            agent = target(case.agent_inputs, case.started_at)
            asked: list[FunctionCallFromLLM] = []

            async def record(function_calls: Sequence[FunctionCallFromLLM]) -> None:
                asked.extend(function_calls)  # recorded, never run

            async def record_one(item: Any) -> None:
                asked.append(FunctionCallFromLLM(item.function_name, item.tool_call_id, item.arguments, item.context))

            agent.llm.run_function_calls = record
            if hasattr(agent.llm, "_run_function_calls_past_extensions"):  # Pipecat 1.19: where extensions' calls go
                agent.llm._run_function_calls_past_extensions = record
            agent.llm._run_function_call = record_one  # the last step of every path to a tool
            signed = _signatures(case) if _speaks_gemini(agent.llm) else []
            messages: list[Any] = [*agent.context.get_messages(), *_messages(case), *signed]
            context = LLMContext(messages=messages, tools=agent.context.tools, tool_choice=agent.context.tool_choice)
            errors = _Errors()
            reply = _Reply(errors.done, errors.errors)
            task = PipelineTask(Pipeline([errors, agent.llm, reply]))
            runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
            try:
                await task.queue_frame(LLMContextFrame(context=context))
                try:
                    await asyncio.wait_for(errors.done.wait(), self._timeout)
                except TimeoutError:
                    return Observation(error=f"no answer from the model within {self._timeout:g} s")
            finally:
                await task.cancel()
                await asyncio.wait_for(runner, 10)
        except TimeoutError:
            return Observation(error="the replay's pipeline did not stop within 10 s")
        except Exception as exc:
            return Observation(error=_reason(exc))
        model = getattr(getattr(agent.llm, "_settings", None), "model", None)
        if errors.errors:
            return Observation(error="; ".join(errors.errors), model=model)
        unique = {c.tool_call_id: c for c in asked}.values()  # a call may be recorded at two of its steps
        calls = tuple(
            ToolCall(id=c.tool_call_id, name=c.function_name, arguments=dict(c.arguments or {})) for c in unique
        )
        return Observation(said="".join(reply.words).strip(), tool_calls=calls, model=model)
