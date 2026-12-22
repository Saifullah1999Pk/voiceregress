"""Judging one response against a test's expectations. Plain code: the same response always gets the same answer."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from voiceregress.evaluation.numbers import said_numbers
from voiceregress.evaluation.phrases import found
from voiceregress.evaluation.rules import argument_numbers, as_number, never_said, unsaid
from voiceregress.schema.cases import (
    INVALID_JSON,
    ArgumentSaidCheck,
    Expectation,
    HeardCheck,
    HeardNumberCheck,
    NotSaidCheck,
    Step,
    TestCase,
    ToolCall,
    ToolCalledCheck,
    ToolResult,
    Turn,
    replay_steps,
)
from voiceregress.schema.contracts import Observation


def judge(case: TestCase, seen: Observation) -> list[str]:
    """Why the response fails; empty when it passes."""
    if case.mode == "audio":
        return _hearing(case, seen.heard)
    if not seen.said.strip() and not seen.tool_calls:
        return ["the agent said nothing and called no tool"]
    given = [text for step in replay_steps(case) if (text := _given(step)) is not None]
    return [reason for expected in case.expect for reason in _judge(expected, seen, given)]


def _given(step: Step) -> str | None:
    """Where a number may come from: the caller's lines and the results of the agent's tools."""
    if isinstance(step, ToolResult):
        return step.content
    return step.text if isinstance(step, Turn) and step.speaker == "caller" else None


def _hearing(case: TestCase, heard: str) -> list[str]:
    """Audio tests judge what the recogniser heard, nothing the agent did (ADR-08)."""
    if not heard.strip():
        return ["the recogniser heard nothing"]
    reasons = []
    for expected in case.expect:
        if isinstance(expected, HeardCheck) and found(expected.pattern, heard) is None:
            reasons.append(f"heard {heard!r}, which does not match {expected.pattern!r}")
        elif isinstance(expected, HeardNumberCheck) and Decimal(expected.number) not in _heard_numbers(heard):
            reasons.append(f"heard {heard!r}, which does not hold the number {expected.number}")
    return reasons


def _heard_numbers(heard: str) -> set[Decimal]:
    """Numbers as heard: a comma that is not inside a number ends one, so "fourteen, fifty" is not 1450."""
    return {n for part in re.split(r"(?<!\d),|,(?!\d)", heard) for n in said_numbers(part)}


def _judge(expected: Expectation, seen: Observation, caller: list[str]) -> list[str]:
    if isinstance(expected, HeardCheck | HeardNumberCheck):  # the schema keeps them out of transcript tests
        return [f"the check {expected.check} belongs in an audio test"]
    if isinstance(expected, NotSaidCheck):
        words = found(expected.pattern, seen.said)
        return [] if words is None else [f"the agent said {words!r} and must not"]
    calls = [c for c in seen.tool_calls if c.name == expected.tool]
    if isinstance(expected, ArgumentSaidCheck):
        return [reason for c in calls if (reason := _argument_said(expected, c, caller))]
    if isinstance(expected, ToolCalledCheck):
        wanted = expected.arguments or {}
        if any(all(k in c.arguments and _same(c.arguments[k], v) for k, v in wanted.items()) for c in calls):
            return []
        got = "; ".join(f"{c.name} {c.arguments}" for c in seen.tool_calls) or "no tool call"
        return [
            f"expected {expected.tool} with {wanted}, got {got}" if wanted else f"expected {expected.tool}, got {got}"
        ]
    return [f"{expected.tool} was called and must not be"] if calls else []


def _argument_said(expected: ArgumentSaidCheck, call: ToolCall, caller: list[str]) -> str | None:
    if INVALID_JSON in call.arguments:
        return f"{expected.tool} was called with arguments that are not valid JSON"
    value = call.arguments.get(expected.argument)
    if value is None:
        return None
    if not argument_numbers(value):  # judged as passing, a mistake written another way would go unseen
        return f"{expected.tool} was called with {expected.argument} = {value!r}, which is not a number"
    number = never_said(value, caller, expected.unit)
    return None if number is None else unsaid(expected.tool, expected.argument, number)


def _same(got: Any, wanted: Any) -> bool:
    a, b = as_number(got), as_number(wanted)
    return a == b if a is not None and b is not None else bool(got == wanted)
