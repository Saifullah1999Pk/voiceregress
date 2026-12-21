"""The test case, version 1: everything one replay needs, so it runs without the call it came from."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field

from voiceregress.schema.base import Model, Pattern
from voiceregress.schema.calls import SafeId, Speaker


class Turn(Model):
    type: Literal["turn"] = "turn"
    speaker: Speaker
    text: str


# A tool call whose arguments were not valid JSON has only this argument, holding the text as it came.
INVALID_JSON = "invalid_json"


class ToolCall(Model):
    type: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResult(Model):
    type: Literal["tool_result"] = "tool_result"
    call_id: str
    ok: bool
    content: str


Step = Annotated[Turn | ToolCall | ToolResult, Field(discriminator="type")]


class ArgumentSaidCheck(Model):
    """Every call of ``tool`` uses a number the caller said for ``argument``."""

    check: Literal["argument_said"] = "argument_said"
    tool: str
    argument: str
    unit: Literal["minutes"] | None = None


class ToolCalledCheck(Model):
    """``tool`` is called, with at least these arguments."""

    check: Literal["tool_called"] = "tool_called"
    tool: str
    arguments: dict[str, Any] | None = None


class ToolNotCalledCheck(Model):
    check: Literal["tool_not_called"] = "tool_not_called"
    tool: str


class NotSaidCheck(Model):
    """The agent's words do not match ``pattern``, a regular expression."""

    check: Literal["not_said"] = "not_said"
    pattern: Pattern


Expectation = Annotated[
    ArgumentSaidCheck | ToolCalledCheck | ToolNotCalledCheck | NotSaidCheck, Field(discriminator="check")
]


class Origin(Model):
    call_id: SafeId
    rule: str
    event_seq: int


class Approval(Model):
    by: str = Field(min_length=1)
    at: AwareDatetime
    content_hash: str


class TestCase(Model):
    __test__ = False  # not a pytest class

    schema_version: Literal[1]
    test_id: SafeId
    description: str | None = None
    mode: Literal["transcript", "audio"]
    origin: Origin
    started_at: AwareDatetime = Field(description="When the original call started; an agent may depend on it")
    agent_inputs: dict[str, Any] = {}
    history: list[Step] = []
    caller_lines: list[str] = Field(min_length=1, description="What the caller says next; the agent answers all of it")
    expect: list[Expectation] = Field(min_length=1)
    approval: Approval | None = None


def content_hash(case: TestCase) -> str:
    """SHA-256 of the test without its approval, the same on every machine (ADR-04)."""
    content = case.model_dump(mode="json", exclude={"approval"}, exclude_none=True)
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
