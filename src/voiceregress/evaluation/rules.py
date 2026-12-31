"""Rules that find problems in a recorded call. A project names its own tools and arguments; none are built in."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Self

from pydantic import ConfigDict, model_validator

from voiceregress.evaluation.numbers import said_numbers
from voiceregress.evaluation.phrases import found, says
from voiceregress.schema.base import Model, Pattern, SchemaError, parse
from voiceregress.schema.calls import CallRecord, Event, NoteEvent, SafeId, ToolCallEvent, ToolResultEvent, TurnEvent
from voiceregress.schema.cases import ArgumentSaidCheck, NotSaidCheck, ToolAcceptedCheck, ToolNotCalledCheck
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


def _caller(event: Event) -> bool:
    return isinstance(event, TurnEvent) and event.speaker == "caller"


def _just_said(call: CallRecord, seq: int) -> tuple[int, ...]:
    """The caller's last lines before this event, back to the last thing the agent did."""
    lines: list[int] = []
    fresh = True
    for event in call.events:
        if event.seq >= seq:
            break
        if _caller(event):
            lines = [event.seq] if fresh else [*lines, event.seq]
        fresh = not _caller(event)
    return tuple(lines)


@dataclass(frozen=True)
class ArgumentSaid:
    """The agent gave ``tool`` a number for ``argument`` that the caller had not said.

    ``from_tools``: a number a tool's result gave counts too (a total the tool worked out). Off by default: a tool that
    lists the free times has not chosen one for the caller."""

    tool: str
    argument: str
    unit: Literal["minutes"] | None = None
    id: str = "argument_said"
    from_tools: bool = False

    def check(self, call: CallRecord) -> list[Finding]:
        findings: list[Finding] = []
        reported: set[Decimal] = set()
        caller: list[str] = []
        told: list[str] = []  # what the agent's tools answered, counted only with from_tools
        for event in call.events:
            if isinstance(event, TurnEvent) and event.speaker == "caller":
                caller.append(event.text)
            elif isinstance(event, ToolResultEvent) and self.from_tools:
                told.append(event.content)
            elif isinstance(event, NoteEvent) and self.from_tools:
                told.append(event.text)  # the agent's code gave it, as a tool would
            if not caller or not isinstance(event, ToolCallEvent) or event.name != self.tool:
                continue  # with no caller line at all, the record cannot show what was never said
            number = never_said(event.arguments.get(self.argument), caller + told, self.unit)
            if number is None or number in reported:
                continue
            reported.add(number)
            findings.append(
                Finding(
                    rule=self.id,
                    event_seq=event.seq,
                    message=unsaid(self.tool, self.argument, number),
                    evidence=_just_said(call, event.seq),
                    expectation=ArgumentSaidCheck(
                        tool=self.tool, argument=self.argument, unit=self.unit, from_tools=self.from_tools or None
                    ),
                )
            )
        return findings


@dataclass(frozen=True)
class RequiredFirst:
    """``tool`` was called before the agent had said every pattern in ``said`` and used every tool in ``tools``."""

    tool: str
    said: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    id: str = "required_first"

    def check(self, call: CallRecord) -> list[Finding]:
        answers = {e.call_id: e for e in call.events if isinstance(e, ToolResultEvent)}
        lines: list[str] = []
        used: list[ToolCallEvent] = []
        findings: list[Finding] = []
        # with no agent line at all, the record cannot show what was never said
        said = self.said if any(isinstance(e, TurnEvent) and e.speaker == "agent" for e in call.events) else ()
        for event in call.events:
            if isinstance(event, TurnEvent) and event.speaker == "agent":
                lines.append(event.text)
            elif isinstance(event, ToolCallEvent):
                if event.name == self.tool:
                    # a call with no recorded result counts as done: the record cannot show that it failed
                    done = {
                        c.name
                        for c in used
                        if (answer := answers.get(c.id)) is None or (answer.ok and answer.seq < event.seq)
                    }
                    missing = [f"the agent had said '{p}'" for p in said if not any(says(p, t) for t in lines)]
                    missing += [f"{t} had succeeded" for t in self.tools if t not in done]
                    if missing:
                        findings.append(
                            Finding(
                                rule=self.id,
                                event_seq=event.seq,
                                message=f"{self.tool} was called before {' and before '.join(missing)}",
                                evidence=_just_said(call, event.seq),
                                expectation=ToolNotCalledCheck(tool=self.tool),
                            )
                        )
                used.append(event)
        return findings


@dataclass(frozen=True)
class NeverSay:
    """The agent said something that matches ``pattern``."""

    pattern: str
    id: str = "never_say"

    def check(self, call: CallRecord) -> list[Finding]:
        return [
            Finding(
                rule=self.id,
                event_seq=event.seq,
                message=f"the agent said {words!r}, which it must never say",
                evidence=_just_said(call, event.seq),
                expectation=NotSaidCheck(pattern=self.pattern),
            )
            for event in call.events
            if isinstance(event, TurnEvent) and event.speaker == "agent" and (words := found(self.pattern, event.text))
        ]


@dataclass(frozen=True)
class ToolRefused:
    """The agent's own code refused a call of ``tool`` (its result says so, and the tool did not raise): the model asked
    for something the agent does not take. Its test checks the next call with the project's check (Milestone 32)."""

    tool: str
    id: str = "tool_refused"
    raised: bool = False  # a call whose tool raised counts too (LiveKit's tools refuse by raising ToolError)

    def check(self, call: CallRecord) -> list[Finding]:
        calls = {e.id: e for e in call.events if isinstance(e, ToolCallEvent) and e.name == self.tool}
        return [
            Finding(
                rule=self.id,
                event_seq=calls[e.call_id].seq,
                message=f"the agent's code refused {self.tool} {calls[e.call_id].arguments}: {e.content[:120]!r}",
                evidence=(e.seq,),
                expectation=ToolAcceptedCheck(tool=self.tool, refused=dict(calls[e.call_id].arguments)),
            )
            for e in call.events
            if isinstance(e, ToolResultEvent) and e.call_id in calls and not e.ok and (self.raised or not e.raised)
        ]


@dataclass(frozen=True)
class AskedAgain:
    """The agent asked ``question`` after the caller had said ``answer``, or after ``answered_by`` had succeeded."""

    question: str
    answer: str | None = None
    answered_by: str | None = None
    id: str = "asked_again"

    def check(self, call: CallRecord) -> list[Finding]:
        names = {e.id: e.name for e in call.events if isinstance(e, ToolCallEvent)}
        answered: int | None = None
        findings: list[Finding] = []
        for event in call.events:
            if isinstance(event, ToolResultEvent):
                if event.ok and names[event.call_id] == self.answered_by:
                    answered = event.seq
            elif not isinstance(event, TurnEvent):
                continue
            elif event.speaker == "caller":
                if self.answer and says(self.answer, event.text):
                    answered = event.seq
            elif answered is not None and (words := found(self.question, event.text)):
                findings.append(
                    Finding(
                        rule=self.id,
                        event_seq=event.seq,
                        message=f"the agent asked {words!r} again, after it had been answered",
                        evidence=(answered,),
                        expectation=NotSaidCheck(pattern=self.question),
                    )
                )
        return findings


class _Config(Model):
    model_config = ConfigDict(extra="forbid")  # a misspelt setting must not be ignored

    rule: str
    name: SafeId | None = None  # tells two rules of one kind apart, in findings and in file names

    @property
    def id(self) -> str:
        return self.name or self.rule


class _ArgumentSaid(_Config):
    tool: str
    argument: str
    unit: Literal["minutes"] | None = None
    from_tools: bool = False

    def build(self) -> Rule:
        return ArgumentSaid(self.tool, self.argument, self.unit, self.id, self.from_tools)


class _RequiredFirst(_Config):
    tool: str
    said: tuple[Pattern, ...] = ()
    tools: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.said and not self.tools:
            raise ValueError("required_first needs 'said' or 'tools': what must come first")
        return self

    def build(self) -> Rule:
        return RequiredFirst(self.tool, self.said, self.tools, self.id)


class _NeverSay(_Config):
    pattern: Pattern

    def build(self) -> Rule:
        return NeverSay(self.pattern, self.id)


class _AskedAgain(_Config):
    question: Pattern
    answer: Pattern | None = None
    answered_by: str | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not self.answer and not self.answered_by:
            raise ValueError("asked_again needs 'answer' or 'answered_by': what answers the question")
        return self

    def build(self) -> Rule:
        return AskedAgain(self.question, self.answer, self.answered_by, self.id)


class _ToolRefused(_Config):
    tool: str
    raised: bool = False

    def build(self) -> Rule:
        return ToolRefused(self.tool, self.id, self.raised)


_KINDS: dict[str, type[_ArgumentSaid | _RequiredFirst | _NeverSay | _AskedAgain | _ToolRefused]] = {
    "argument_said": _ArgumentSaid,
    "required_first": _RequiredFirst,
    "never_say": _NeverSay,
    "asked_again": _AskedAgain,
    "tool_refused": _ToolRefused,
}


def build_rule(config: Any) -> Rule:
    """One entry of the project's ``rules`` list."""
    name = config.get("rule") if isinstance(config, dict) else None
    if not isinstance(name, str) or name not in _KINDS:
        raise SchemaError(f"rule: {name!r} is not a rule; the rules are {', '.join(_KINDS)}")
    return parse(_KINDS[name], config).build()
