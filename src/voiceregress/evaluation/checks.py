"""Judging one response against a test's expectations. Plain code: the same response always gets the same answer."""

from __future__ import annotations

from typing import Any

from voiceregress.evaluation.rules import as_number, never_said
from voiceregress.schema.cases import ArgumentSaidCheck, Expectation, TestCase, ToolCalledCheck, Turn
from voiceregress.schema.contracts import Observation


def judge(case: TestCase, seen: Observation) -> list[str]:
    """Why the response fails; empty when it passes."""
    if not seen.said.strip() and not seen.tool_calls:
        return ["the agent said nothing and called no tool"]
    caller = [s.text for s in case.history if isinstance(s, Turn) and s.speaker == "caller"] + case.caller_lines
    return [reason for expected in case.expect for reason in _judge(expected, seen, caller)]


def _judge(expected: Expectation, seen: Observation, caller: list[str]) -> list[str]:
    calls = [c for c in seen.tool_calls if c.name == expected.tool]
    if isinstance(expected, ArgumentSaidCheck):
        invented = [never_said(c.arguments.get(expected.argument), caller, expected.unit) for c in calls]
        return [
            f"{expected.tool} was called with {expected.argument} = {number}, which the caller had not said"
            for number in invented
            if number is not None
        ]
    if isinstance(expected, ToolCalledCheck):
        wanted = expected.arguments or {}
        if any(all(k in c.arguments and _same(c.arguments[k], v) for k, v in wanted.items()) for c in calls):
            return []
        got = "; ".join(f"{c.name} {c.arguments}" for c in seen.tool_calls) or "no tool call"
        return [
            f"expected {expected.tool} with {wanted}, got {got}" if wanted else f"expected {expected.tool}, got {got}"
        ]
    return [f"{expected.tool} was called and must not be"] if calls else []


def _same(got: Any, wanted: Any) -> bool:
    a, b = as_number(got), as_number(wanted)
    return a == b if a is not None and b is not None else bool(got == wanted)
