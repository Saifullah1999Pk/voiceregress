"""What the parts of the harness ask of each other. Recording and replay are separate: a call that was captured is not
always one that can be reproduced."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import Expectation, Mode, TestCase, ToolCall


@dataclass(frozen=True)
class Finding:
    """One problem in a call. ``event_seq`` is where it happened; ``evidence`` the other events that show it."""

    rule: str
    event_seq: int
    message: str
    evidence: tuple[int, ...]
    expectation: Expectation


@dataclass(frozen=True)
class Observation:
    """The agent's response to one replay. With ``error`` set there was no response to judge."""

    said: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    heard: str = ""  # audio replay: what the recogniser heard
    model: str | None = None
    error: str | None = None
    # the project's checks of the tools (Milestone 32): the tools they were run on, and the calls they refused (index
    # in tool_calls, and why)
    checked: frozenset[str] = frozenset()
    refusals: tuple[tuple[int, str], ...] = ()


# Builds the agent under test from the call's inputs and start time. Its result is for the driver to understand.
Target = Callable[[dict[str, Any], datetime], Any]


@dataclass
class CaseResult:
    test_id: str
    passed: int = 0
    failures: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    models: set[str] = field(default_factory=set)


class CallSource(Protocol):
    """Reads one saved call. Refuses a file it cannot convert fully, and never fills in a guess."""

    def load(self, path: Path) -> CallRecord: ...


class CallStore(Protocol):
    """``get`` returns exactly what ``put`` saved. A stored call is never overwritten."""

    def put(self, call: CallRecord) -> None: ...
    def get(self, call_id: str) -> CallRecord: ...
    def ids(self) -> Iterable[str]: ...


class CallRecorder(Protocol):
    """Captures a live call. A recording failure never affects the call; the record then lists what is missing."""

    def attach(self, session: object, store: CallStore) -> None: ...


class Rule(Protocol):
    """Finds problems in a recorded call: same call in, same findings out; no files, network or clock."""

    @property
    def id(self) -> str: ...
    def check(self, call: CallRecord) -> list[Finding]: ...


class ReplayDriver(Protocol):
    """Runs one test once. Never runs the agent's real tools."""

    @property
    def mode(self) -> Mode: ...
    def blockers(self, case: TestCase, target: Target) -> list[str]:
        """Every reason this test cannot run, found before anything runs."""
        ...

    async def run(self, case: TestCase, target: Target) -> Observation:
        """A timeout or a provider failure is an Observation with ``error``, never an exception."""
        ...
