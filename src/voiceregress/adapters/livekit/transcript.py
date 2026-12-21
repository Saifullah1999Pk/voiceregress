"""Transcript replay on LiveKit Agents: what the agent decides, given the words that were heard.

It asks the agent's own model for its next step with the agent's own instructions and tools, and stops there. The tool
calls the model asks for are recorded; no tool code runs (ADR-03).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any, Literal

from livekit.agents import Agent, APIConnectOptions, llm

from voiceregress.schema.cases import TestCase, ToolCall, Turn
from voiceregress.schema.contracts import Observation, Target


class TranscriptDriver:
    """The target must return a new ``Agent`` with its own ``llm``: it is built for each replay and closed after it."""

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
        except Exception as exc:
            return [f"the agent could not be built: {_reason(exc)}"]
        if not isinstance(agent, Agent):
            return [f"the target returned {type(agent).__name__}, not a LiveKit Agent"]
        found = [] if isinstance(agent.llm, llm.LLM) else ["the agent has no model (Agent.llm)"]
        tools = llm.ToolContext(agent.tools).function_tools
        # A check on a tool the agent lost would pass without testing anything.
        missing = sorted({e.tool for e in case.expect} - set(tools))
        return found + [f"the agent has no tool named {name}" for name in missing]

    async def run(self, case: TestCase, target: Target) -> Observation:
        model: llm.LLM[Any] | None = None
        try:
            agent = target(case.agent_inputs, case.started_at)
            assert isinstance(agent.llm, llm.LLM)  # blockers() checked it
            model = agent.llm
            return await asyncio.wait_for(self._next_step(case, agent, model), self._timeout)
        except TimeoutError:
            return Observation(
                error=f"no complete answer within {self._timeout} s", model=model.model if model else None
            )
        except Exception as exc:
            return Observation(error=_reason(exc), model=model.model if model else None)
        finally:
            if model is not None:
                with contextlib.suppress(Exception):
                    await model.aclose()

    async def _next_step(self, case: TestCase, agent: Agent, model: llm.LLM[Any]) -> Observation:
        said, calls = "", []
        options = APIConnectOptions(max_retry=0, timeout=self._timeout)  # retrying is the caller's decision
        async with model.chat(
            chat_ctx=_conversation(case, agent), tools=llm.ToolContext(agent.tools).flatten(), conn_options=options
        ) as stream:
            async for chunk in stream:
                if chunk.delta is None:
                    continue
                said += chunk.delta.content or ""
                calls += [
                    ToolCall(id=c.call_id, name=c.name, arguments=_arguments(c.arguments))
                    for c in chunk.delta.tool_calls
                ]
        return Observation(said=said, tool_calls=tuple(calls), model=model.model)


def _conversation(case: TestCase, agent: Agent) -> llm.ChatContext:
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="system", content=str(agent.instructions))
    names: dict[str, str] = {}
    for step in case.history:
        if isinstance(step, Turn):
            ctx.add_message(role="user" if step.speaker == "caller" else "assistant", content=step.text)
        elif isinstance(step, ToolCall):
            names[step.id] = step.name
            ctx.items.append(llm.FunctionCall(call_id=step.id, name=step.name, arguments=json.dumps(step.arguments)))
        else:
            # A refusal is an answer the agent reads, not a crashed tool, so is_error stays False.
            name = names.get(step.call_id, "")
            ctx.items.append(
                llm.FunctionCallOutput(call_id=step.call_id, name=name, output=step.content, is_error=False)
            )
    for line in case.caller_lines:
        ctx.add_message(role="user", content=line)
    return ctx


def _arguments(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        value = None
    return value if isinstance(value, dict) else {"invalid_json": raw}


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]
