"""Judging one response against a test's expectations. Plain code: the same response always gets the same answer."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from voiceregress.evaluation.numbers import said_numbers
from voiceregress.evaluation.phrases import found
from voiceregress.evaluation.rules import argument_numbers, as_number, never_said, unsaid
from voiceregress.schema.cases import (
    HEARING,
    HEARING_MODES,
    INVALID_JSON,
    ArgumentSaidCheck,
    Expectation,
    HeardCheck,
    HeardNumberCheck,
    Note,
    NotSaidCheck,
    TestCase,
    ToolAcceptedCheck,
    ToolCall,
    ToolCalledCheck,
    ToolResult,
    Turn,
    replay_steps,
)
from voiceregress.schema.contracts import Observation


def judge(case: TestCase, seen: Observation) -> list[str]:
    """Why the response fails; empty when it passes."""
    if case.mode in HEARING_MODES:
        return _hearing(case, seen.heard)
    if case.mode == "audio_then_agent":  # each part on its own input; neither stands in for the other (ADR-11)
        hearing = _hearing(case, seen.heard)
        if not seen.heard.strip():
            return hearing  # the agent had nothing to answer
        decision = [f"after hearing {seen.heard!r}: {reason}" for reason in judge_decision(case, seen)]
        return hearing + decision
    return judge_decision(case, seen)


def judge_decision(case: TestCase, seen: Observation) -> list[str]:
    """The agent's step, judged against what the caller really said: in an audio_then_agent test, its caller line is
    what the person who listened wrote, and the agent was given what the recogniser heard."""
    if not seen.said.strip() and not seen.tool_calls:
        return ["the agent said nothing and called no tool"]
    steps = replay_steps(case)
    caller = [s.text for s in steps if isinstance(s, Turn) and s.speaker == "caller"]
    told = [s.content if isinstance(s, ToolResult) else s.text for s in steps if isinstance(s, ToolResult | Note)]
    checks = [expected for expected in case.expect if case.mode == "transcript" or expected.check not in HEARING]
    return [reason for expected in checks for reason in _judge(expected, seen, caller, told)]


def _hearing(case: TestCase, heard: str) -> list[str]:
    """What the recogniser heard; nothing the agent did (ADR-08)."""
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


def _judge(expected: Expectation, seen: Observation, caller: list[str], told: list[str]) -> list[str]:
    if isinstance(expected, HeardCheck | HeardNumberCheck):  # the schema keeps them out of transcript tests
        return [f"the check {expected.check} belongs in an audio test"]
    if isinstance(expected, NotSaidCheck):
        words = found(expected.pattern, seen.said)
        return [] if words is None else [f"the agent said {words!r} and must not"]
    calls = [c for c in seen.tool_calls if c.name == expected.tool]
    if isinstance(expected, ToolAcceptedCheck):
        if not calls:
            got = "; ".join(f"{c.name} {c.arguments}" for c in seen.tool_calls) or "no tool call"
            return [f"expected {expected.tool}, got {got}"] if expected.called else []
        if expected.tool not in seen.checked:  # nothing judged it: it must never count as passed (ADR-07)
            return [f"the project's check of {expected.tool} was not run"]
        return [
            f"the agent's check refused {expected.tool} {seen.tool_calls[i].arguments}: {reason}"
            for i, reason in seen.refusals
            if seen.tool_calls[i].name == expected.tool
        ]
    if isinstance(expected, ArgumentSaidCheck):
        given = caller + told if expected.from_tools else caller
        return [reason for c in calls if (reason := _argument_said(expected, c, given))]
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
