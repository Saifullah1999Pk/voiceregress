"""Rules that find problems in a recorded call. A project names its own tools and arguments; none are built in."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from voiceregress.evaluation.numbers import said_numbers
from voiceregress.schema.base import Model, SchemaError, parse
from voiceregress.schema.calls import CallRecord, ToolCallEvent, TurnEvent
from voiceregress.schema.cases import ArgumentSaidCheck
from voiceregress.schema.contracts import Finding, Rule


def as_number(value: Any) -> Decimal | None:
    """A tool argument as a number; None when it is not one."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def unsaid(tool: str, argument: str, number: Decimal) -> str:
    return f"{tool} was called with {argument} = {number}, which the caller had not said"


def argument_numbers(value: Any) -> set[Decimal]:
    """The numbers in a tool argument, also when a model wrote it as text ("45 minutes")."""
    number = as_number(value)
    if number is not None:
        return {number}
    return said_numbers(value) if isinstance(value, str) else set()


def never_said(value: Any, lines: Iterable[str], unit: Literal["minutes"] | None) -> Decimal | None:
    """A number in the argument that no line has; None when there is none."""
    numbers = argument_numbers(value)
    if not numbers:
        return None
    said = {number for line in lines for number in said_numbers(line, unit)}
    return None if numbers & said else max(numbers)


@dataclass(frozen=True)
class ArgumentSaid:
    """The agent gave ``tool`` a number for ``argument`` that the caller had not said."""

    tool: str
    argument: str
    unit: Literal["minutes"] | None = None
    id: str = "argument_said"

    def check(self, call: CallRecord) -> list[Finding]:
        findings: list[Finding] = []
        reported: set[Decimal] = set()
        caller: list[TurnEvent] = []
        latest: list[int] = []  # the caller's lines since the agent last did something
        fresh = True
        for event in call.events:
            if isinstance(event, TurnEvent) and event.speaker == "caller":
                caller.append(event)
                latest = [event.seq] if fresh else [*latest, event.seq]
                fresh = False
                continue
            fresh = True
            if not caller or not isinstance(event, ToolCallEvent) or event.name != self.tool:
                continue  # with no caller line at all, the record cannot show what was never said
            number = never_said(event.arguments.get(self.argument), (t.text for t in caller), self.unit)
            if number is None or number in reported:
                continue
            reported.add(number)
            findings.append(
                Finding(
                    rule=self.id,
                    event_seq=event.seq,
                    message=unsaid(self.tool, self.argument, number),
                    evidence=tuple(latest),
                    expectation=ArgumentSaidCheck(tool=self.tool, argument=self.argument, unit=self.unit),
                )
            )
        return findings


class _ArgumentSaidConfig(Model):
    rule: Literal["argument_said"]
    tool: str
    argument: str
    unit: Literal["minutes"] | None = None


def build_rule(config: Any) -> Rule:
    """One entry of the project's ``rules`` list."""
    name = config.get("rule") if isinstance(config, dict) else None
    if name != "argument_said":
        raise SchemaError(f"rule: {name!r} is not a rule; the only one is 'argument_said'")
    settings = parse(_ArgumentSaidConfig, config)
    if settings.model_extra:
        raise SchemaError(f"rule argument_said does not take: {', '.join(settings.model_extra)}")
    return ArgumentSaid(settings.tool, settings.argument, settings.unit)
