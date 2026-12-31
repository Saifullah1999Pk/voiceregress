"""The test case, version 1: everything one replay needs, so it runs without the call it came from."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field, field_validator, model_validator

from voiceregress.schema.base import Model, Pattern, Signature
from voiceregress.schema.calls import NoteRole, SafeId, Speaker


class Turn(Model):
    type: Literal["turn"] = "turn"
    speaker: Speaker
    text: str
    signature: Signature | None = Field(
        default=None, description="The model's opaque state for this step (Gemini's thought signature), base64"
    )


# A tool call whose arguments were not valid JSON has only this argument, holding the text as it came.
INVALID_JSON = "invalid_json"


class ToolCall(Model):
    type: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    arguments: dict[str, Any]
    signature: Signature | None = Field(
        default=None, description="The model's opaque state for this step (Gemini's thought signature), base64"
    )


class ToolResult(Model):
    type: Literal["tool_result"] = "tool_result"
    call_id: str
    ok: bool
    content: str
    raised: bool | None = Field(default=None, description="The tool raised: the replay gives the model an error")


class Note(Model):
    """A message the agent's own code added (ADR-10): replayed to the model in its role."""

    type: Literal["note"] = "note"
    role: NoteRole
    text: str


Step = Annotated[Turn | ToolCall | ToolResult | Note, Field(discriminator="type")]


class ArgumentSaidCheck(Model):
    """Every call of ``tool`` uses a number the caller said for ``argument``."""

    check: Literal["argument_said"] = "argument_said"
    tool: str
    argument: str
    unit: Literal["minutes"] | None = None
    from_tools: bool | None = Field(default=None, description="True: a number a tool's result gave counts too")


class ToolCalledCheck(Model):
    """``tool`` is called, with at least these arguments."""

    check: Literal["tool_called"] = "tool_called"
    tool: str
    arguments: dict[str, Any] | None = None


class ToolNotCalledCheck(Model):
    check: Literal["tool_not_called"] = "tool_not_called"
    tool: str


class ToolAcceptedCheck(Model):
    """Every call of ``tool`` is one the project's check of it (``tool_checks``, the agent's own) takes: the model
    asks for nothing the agent's code refuses. No tool is run (ADR-03, ADR-13)."""

    check: Literal["tool_accepted"] = "tool_accepted"
    tool: str
    refused: dict[str, Any] = Field(
        description="The arguments of the call the agent's code refused, in the recorded step: the check must refuse "
        "them, at approval and before every run"
    )
    called: bool = Field(default=False, description="The agent must call the tool (else telling the caller passes)")


class NotSaidCheck(Model):
    """The agent's words do not match ``pattern``, a regular expression."""

    check: Literal["not_said"] = "not_said"
    pattern: Pattern


class HeardCheck(Model):
    """Audio tests: what the recogniser heard matches ``pattern``, a regular expression."""

    check: Literal["heard"] = "heard"
    pattern: Pattern


class HeardNumberCheck(Model):
    """Audio tests: the recogniser heard ``number`` (in digits or in words)."""

    check: Literal["heard_number"] = "heard_number"
    number: int


Expectation = Annotated[
    ArgumentSaidCheck
    | ToolCalledCheck
    | ToolNotCalledCheck
    | ToolAcceptedCheck
    | NotSaidCheck
    | HeardCheck
    | HeardNumberCheck,
    Field(discriminator="check"),
]
HEARING = ("heard", "heard_number")  # the checks of audio tests; the others judge what the agent did
# audio_then_agent: the clip goes through the recogniser, what it heard to the agent, and both are judged (ADR-11).
# barge_in: the clip into the agent's own session while the agent speaks at its recorded times (ADR-12).
Mode = Literal["transcript", "audio", "audio_then_agent", "barge_in"]
CLIP_MODES = ("audio", "audio_then_agent", "barge_in")  # tests that play a clip of the caller
HEARING_MODES = ("audio", "barge_in")  # tests that judge only what was heard


class Span(Model):
    """A stretch of a clip, in ms from its start."""

    from_ms: int = Field(ge=0)
    to_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _in_order(self) -> Span:
        if self.to_ms <= self.from_ms:
            raise ValueError("a span's from_ms must be before its to_ms")
        return self


class AudioClip(Model):
    """The caller's audio for an audio test: a WAV file next to the test, and where it was in the call."""

    file: str = Field(pattern=r"^[\w./-]+\.wav$", description="A WAV file, relative to the test's folder")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    sample_rate: int = Field(gt=0)
    from_ms: int = Field(ge=0)
    to_ms: int

    @field_validator("file")
    @classmethod
    def _inside_the_folder(cls, file: str) -> str:
        if file.startswith("/") or ".." in file.split("/"):
            raise ValueError(f"{file} must be inside the test's folder")
        return file

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> AudioClip:
        if self.to_ms <= self.from_ms:
            raise ValueError(f"to_ms ({self.to_ms}) must come after from_ms ({self.from_ms})")
        return self


class Origin(Model):
    call_id: SafeId
    rule: str
    event_seq: int


class Approval(Model):
    by: str = Field(min_length=1)
    at: AwareDatetime
    content_hash: str
    listened: bool | None = Field(default=None, description="Audio tests: the person listened to the clip")


class TestCase(Model):
    __test__ = False  # not a pytest class

    schema_version: Literal[1]
    test_id: SafeId
    description: str | None = None
    mode: Mode
    origin: Origin
    started_at: AwareDatetime = Field(description="When the original call started; an agent may depend on it")
    agent_inputs: dict[str, Any] = {}
    history: list[Step] = []
    caller_lines: list[str] = Field(min_length=1, description="What the caller says next; the agent answers all of it")
    expect: list[Expectation] = Field(
        min_length=1,
        description="Audio tests take only heard and heard_number; transcript tests the others; audio_then_agent "
        "tests both, with at least one of the others",
    )
    clip: AudioClip | None = Field(
        default=None, description="Required in a test that plays a clip, refused in a transcript test"
    )
    agent_speech: list[Span] | None = Field(
        default=None,
        description="A barge_in test's: when the agent spoke on the call, in ms from the start of the clip; a span "
        "may run past the clip's end (the agent went on speaking)",
    )
    tool_runs: list[Span] | None = Field(
        default=None,
        description="A barge_in test's: when the agent's tools ran on the call, in ms from the start of the clip (a "
        "mute during tool calls follows them); runs may overlap and run past the clip's end",
    )
    agent_first_spoke_before_ms: int | None = Field(
        default=None,
        ge=0,
        description="A barge_in test's: how long before the clip's start the agent first spoke in the call. "
        "LiveKit's echo-cancellation warm-up (the caller's audio dropped while the agent speaks) runs from then; on "
        "Pipecat, a mute of the agent's first speech is over",
    )
    already_done: list[Step] | None = Field(
        default=None,
        description="What the agent had already done after the caller's lines, in the same reply, ending with a "
        "tool's result or a note of its code: replayed as recorded, and the agent's next step is judged",
    )
    approval: Approval | None = None

    @model_validator(mode="after")
    def _fits_its_mode(self) -> TestCase:
        clip = self.mode in CLIP_MODES
        if clip and self.clip is None:
            raise ValueError(f"an {self.mode} test needs a clip")
        if not clip and self.clip is not None:
            raise ValueError("a transcript test takes no clip")
        article = "an" if self.mode[0] in "aeiou" else "a"
        if self.mode in ("audio_then_agent", "barge_in") and len(self.caller_lines) != 1:
            raise ValueError(f"{article} {self.mode} test holds one caller line: the one in its clip")
        if self.mode == "barge_in":
            if not self.agent_speech:
                raise ValueError("a barge_in test needs agent_speech: when the agent spoke during the clip")
            for before, after in zip(self.agent_speech, self.agent_speech[1:], strict=False):
                if after.from_ms < before.to_ms:
                    raise ValueError("agent_speech: the spans overlap or are out of order")
        else:
            for name in ("agent_speech", "agent_first_spoke_before_ms", "tool_runs"):
                if getattr(self, name) is not None:
                    raise ValueError(f"only a barge_in test takes {name}")
        if self.mode == "audio_then_agent":
            if all(check.check in HEARING for check in self.expect):
                raise ValueError("an audio_then_agent test needs a check of what the agent did (else: mode audio)")
        else:
            for check in self.expect:
                if (check.check in HEARING) != (self.mode in HEARING_MODES):
                    raise ValueError(f"the check {check.check} does not belong in {article} {self.mode} test")
        if self.already_done is not None:
            if clip:
                raise ValueError(f"an {self.mode} test takes no already_done")
            _check_already_done(self.already_done)
        return self


def _check_already_done(steps: list[Step]) -> None:
    """The agent's own steps, each tool call answered, so the model can go on from the last result."""
    if not steps:
        raise ValueError("already_done is empty: leave it out")
    if any(isinstance(s, Turn) and s.speaker == "caller" for s in steps):
        raise ValueError("already_done holds the agent's steps only, no caller line")
    if not isinstance(steps[-1], ToolResult | Note):
        raise ValueError("already_done must end with a tool's result or a note")
    calls = [s.id for s in steps if isinstance(s, ToolCall)]
    if twice := sorted({c for c in calls if calls.count(c) > 1}):
        raise ValueError(f"already_done: two calls with the id {', '.join(twice)}")
    made: set[str] = set()
    answered: set[str] = set()
    for step in steps:
        if isinstance(step, ToolCall):
            made.add(step.id)
        elif isinstance(step, ToolResult):
            if step.call_id in answered:
                raise ValueError(f"already_done: tool call {step.call_id}: two results")
            if step.call_id not in made:
                known = step.call_id in calls
                raise ValueError(
                    f"already_done: tool result {step.call_id}: {'result before its call' if known else 'no call'}"
                )
            answered.add(step.call_id)
    for missing in [c for c in calls if c not in answered]:
        raise ValueError(f"already_done: tool call {missing}: no result")


def replay_steps(case: TestCase) -> list[Step]:
    """Everything a transcript replay gives the model, in order: the history, the caller's lines, what the agent had
    already done since. The model's next step is what the test judges."""
    lines: list[Step] = [Turn(speaker="caller", text=line) for line in case.caller_lines]
    return [*case.history, *lines, *(case.already_done or [])]


def content_hash(case: TestCase) -> str:
    """SHA-256 of the test without its approval, the same on every machine (ADR-04)."""
    content = case.model_dump(mode="json", exclude={"approval"}, exclude_none=True)
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
