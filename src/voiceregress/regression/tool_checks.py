"""The project's checks of its tools (Milestone 32, ADR-13): a pure function per tool, given the arguments the model
asked for and the call's inputs, returning None when the agent's code would take the call, else why it would refuse
it. Nothing of the agent's is run: a check stands in for the part of a tool that decides whether to take a call."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from typing import Any

from voiceregress.schema.cases import INVALID_JSON, TestCase, ToolAcceptedCheck
from voiceregress.schema.contracts import Observation

ToolCheck = Callable[[dict[str, Any], dict[str, Any]], "str | None"]
ToolChecks = Mapping[str, ToolCheck]


class ToolCheckError(ValueError):
    """A check could not judge: none is named for the tool, or it failed."""


def needed(case: TestCase) -> set[str]:
    """The tools a test needs the project's checks of."""
    return {e.tool for e in case.expect if isinstance(e, ToolAcceptedCheck)}


def missing(case: TestCase, checks: ToolChecks | None) -> list[str]:
    """Why the test cannot be judged with these checks."""
    return [
        f"the test needs the project's check of {tool}: name one in voiceregress.yaml (tool_checks: {tool}: "
        "package.module:function)"
        for tool in sorted(needed(case) - set(checks or {}))
    ]


def check_tools(
    case: TestCase, seen: Observation, checks: ToolChecks | None, agent_inputs: dict[str, Any]
) -> Observation:
    """The response with the checks the test needs run on its tool calls."""
    tools = needed(case)
    if not tools or seen.error is not None:
        return seen
    if problems := missing(case, checks):
        raise ToolCheckError(problems[0])
    assert checks is not None
    refusals = []
    for i, call in enumerate(seen.tool_calls):
        if call.name not in tools:
            continue
        if INVALID_JSON in call.arguments:
            refusals.append((i, "its arguments are not valid JSON"))
            continue
        try:
            answer = checks[call.name](dict(call.arguments), dict(agent_inputs))
        except Exception as exc:
            raise ToolCheckError(f"the check of {call.name} failed: {type(exc).__name__}: {exc}"[:300]) from exc
        if answer is not None and not isinstance(answer, str):
            raise ToolCheckError(f"the check of {call.name} returned {answer!r}: it returns None or why it refuses")
        if answer is not None:
            refusals.append((i, answer.strip() or "refused"))
    return dataclasses.replace(seen, checked=frozenset(tools), refusals=tuple(refusals))
