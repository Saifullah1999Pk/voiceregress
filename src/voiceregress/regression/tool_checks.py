"""The project's checks of its tools (Milestone 32, ADR-13): a pure function per tool, given the arguments the model
asked for and the call's inputs, returning None when the agent's code would take the call, else why it would refuse
it. Nothing of the agent's is run: a check stands in for the part of a tool that decides whether to take a call."""

from __future__ import annotations

import copy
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
        if (answer := _ask(checks, call.name, call.arguments, agent_inputs)) is not None:
            refusals.append((i, answer))
    return dataclasses.replace(seen, checked=frozenset(tools), refusals=tuple(refusals))


def _ask(checks: ToolChecks, tool: str, arguments: Any, agent_inputs: dict[str, Any]) -> str | None:
    """The check's answer: None, or why it refuses. It is given copies, so it cannot change the test or the call."""
    try:
        answer = checks[tool](copy.deepcopy(dict(arguments)), copy.deepcopy(dict(agent_inputs)))
    except (Exception, SystemExit) as exc:  # a check that exits must not end the run with its own code
        raise ToolCheckError(f"the check of {tool} failed: {type(exc).__name__}: {exc}"[:300]) from exc
    if answer is not None and not isinstance(answer, str):
        raise ToolCheckError(f"the check of {tool} returned {answer!r}: it returns None or why it refuses")
    return None if answer is None else (answer.strip() or "refused")


def still_refused(case: TestCase, checks: ToolChecks | None, agent_inputs: dict[str, Any]) -> list[str]:
    """Why a check no longer refuses the arguments the agent's code refused on the call: it is not the agent's."""
    problems = []
    for expected in case.expect:
        if not isinstance(expected, ToolAcceptedCheck) or expected.tool not in (checks or {}):
            continue
        assert checks is not None
        if INVALID_JSON in expected.refused:  # judged as a replay's would be: refused without asking the check
            continue
        if _ask(checks, expected.tool, expected.refused, agent_inputs) is None:
            problems.append(
                f"the check of {expected.tool} takes the call the agent's code refused, the one the test was "
                f"approved on ({expected.refused}): it is not the agent's check"
            )
    return problems


def refused_on_the_call(case: TestCase, seen: Observation) -> list[str]:
    """Why the recorded step holds no call the check refuses with the test's stored arguments: they must be that call's,
    or an edited test could be approved on arguments any check refuses."""
    refused = [seen.tool_calls[i] for i, _ in seen.refusals]
    return [
        f"the test's refused arguments {expected.refused} are not a call of {expected.tool} in the recorded step that "
        "the check refuses: the test cannot show it"
        for expected in case.expect
        if isinstance(expected, ToolAcceptedCheck)
        and not any(c.name == expected.tool and c.arguments == expected.refused for c in refused)
    ]
