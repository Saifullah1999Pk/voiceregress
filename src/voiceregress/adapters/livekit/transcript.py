"""Transcript replay on LiveKit Agents: what the agent decides, given the words that were heard.

It asks the agent's own model for its next step with the agent's own instructions and tools, and stops there. The tool
calls the model asks for are recorded; no tool code runs (ADR-03).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from typing import Any, Literal

from livekit.agents import Agent, APIConnectOptions, llm

from voiceregress.schema.cases import (
    INVALID_JSON,
    ArgumentSaidCheck,
    HeardCheck,
    HeardNumberCheck,
    Note,
    NotSaidCheck,
    TestCase,
    ToolCall,
    ToolCalledCheck,
    Turn,
    replay_steps,
)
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
            if not isinstance(agent, Agent):
                return [f"the target returned {type(agent).__name__}, not a LiveKit Agent"]
            tools = _parameters(agent)
        except (Exception, SystemExit) as exc:
            return [f"the agent could not be built: {_reason(exc)}"]
        found = [] if isinstance(agent.llm, llm.LLM) else ["the agent has no model (Agent.llm)"]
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
        except (Exception, SystemExit) as exc:
            return Observation(error=_reason(exc), model=model.model if model else None)
        finally:
            if model is not None:
                with contextlib.suppress(Exception):
                    await model.aclose()

    async def _next_step(self, case: TestCase, agent: Agent, model: llm.LLM[Any]) -> Observation:
        said, calls = "", []
        options = APIConnectOptions(max_retry=0, timeout=self._timeout)  # retrying is the caller's decision
        _sign_this_turn(case, model)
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


# Gemini 3 refuses a function call of the current turn that carries no thought signature. A call recorded with its own
# gets it back; for one with none, Google's placeholder skips that check (Pipecat's Gemini adapter sends the same one).
GOOGLE_PLACEHOLDER_SIGNATURE = b"skip_thought_signature_validator"


def _sign_this_turn(case: TestCase, model: llm.LLM[Any]) -> None:
    """LiveKit's Google plugin sends the signatures it keeps by call id (``_thought_signatures``, not public). Each
    recorded tool call gets the call's own signature back (without it Gemini is in another state, ADR-10); the calls of
    this turn with none recorded get the placeholder. Other models have no such store and are left alone."""
    for signatures in _signature_stores(model):
        for step in replay_steps(case):
            if isinstance(step, ToolCall) and step.signature:
                signatures[step.id] = base64.b64decode(step.signature)  # the schema checked it is base64
        for batch in _batches(case.already_done or []):  # Gemini signs a step's first call; the others go without
            if not any(call.signature for call in batch):
                signatures.setdefault(batch[0].id, GOOGLE_PLACEHOLDER_SIGNATURE)


def _batches(steps: list[Any]) -> list[list[ToolCall]]:
    """The tool calls made together: one after another, with nothing but calls between them."""
    batches: list[list[ToolCall]] = []
    for at, step in enumerate(steps):
        if isinstance(step, ToolCall):
            if at > 0 and isinstance(steps[at - 1], ToolCall):
                batches[-1].append(step)
            else:
                batches.append([step])
    return batches


def _signature_stores(model: Any) -> list[dict[Any, Any]]:
    """The Google plugin's stores in this model and in the models it wraps (order-agent's ``models``, LiveKit's
    FallbackAdapter's ``_llm_instances``), as the recorder finds them."""
    stores, found, seen = [], [model], set()
    while found:
        current = found.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(store := getattr(current, "_thought_signatures", None), dict):
            stores.append(store)
        for inner in ("models", "_llm_instances"):
            if isinstance(getattr(current, inner, None), list):
                found += getattr(current, inner)
    return stores


def _parameters(agent: Agent) -> dict[str, set[str]]:
    """Each tool's argument names, as its model is shown them."""
    described = llm.ToolContext(agent.tools).parse_function_tools("openai")
    return {d["function"]["name"]: set(d["function"]["parameters"].get("properties", {})) for d in described}


def _conversation(case: TestCase, agent: Agent) -> llm.ChatContext:
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="system", content=str(agent.instructions))
    ctx.items += agent.chat_ctx.copy().items
    names: dict[str, str] = {}
    group = ""
    steps = replay_steps(case)
    for at, step in enumerate(steps):
        after = steps[at + 1] if at + 1 < len(steps) else None
        if isinstance(step, Turn) and step.speaker == "agent" and isinstance(after, ToolCall):
            # the agent's words and the calls of the same step: LiveKit groups a message by its id, and the
            # provider is sent one message with both, as on the call
            group = f"step-{after.id}"
            ctx.add_message(role="assistant", content=step.text, id=group)
            continue
        if isinstance(step, Turn):
            ctx.add_message(role="user" if step.speaker == "caller" else "assistant", content=step.text)
        elif isinstance(step, Note):
            ctx.add_message(role=step.role, content=step.text)
        elif isinstance(step, ToolCall):
            names[step.id] = step.name
            group = group or f"step-{step.id}"  # calls made together are one step of the model's
            arguments = json.dumps(step.arguments)
            ctx.items.append(llm.FunctionCall(call_id=step.id, name=step.name, arguments=arguments, group_id=group))
            continue
        else:
            # A refusal is an answer the agent reads (is_error False); a tool that raised gave the model an error.
            name = names.get(step.call_id, "")
            raised = step.raised is True
            ctx.items.append(
                llm.FunctionCallOutput(call_id=step.call_id, name=name, output=step.content, is_error=raised)
            )
        group = ""
    return ctx


def _arguments(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        value = None
    return value if isinstance(value, dict) else {INVALID_JSON: raw}


def _reason(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]
