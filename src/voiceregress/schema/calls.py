"""The call record, version 1: what happened on one call, in order."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from voiceregress.schema.base import Model, Signature

SafeId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]  # it becomes a file name
Speaker = Literal["caller", "agent"]
NoteRole = Literal["developer", "system"]  # a message the agent's own code put in the conversation


class Source(Model):
    framework: str
    agent_name: str
    agent_version: str | None = None
    importer: str


class CallEvent(Model):
    seq: int
    offset_ms: int = Field(ge=0, description="Milliseconds from the start of the call")
    seen_at: int | None = Field(
        default=None,
        ge=1,
        description="The request to the model, counted from 1 in the call, in which this was first in its context: an "
        "agent step seen at request n came from the model's answer to request n - 1",
    )


class TurnEvent(CallEvent):
    type: Literal["turn"] = "turn"
    speaker: Speaker
    text: str
    recogniser: str | None = Field(default=None, description="What transcribed a caller's turn")
    interrupted: bool | None = Field(default=None, description="The line was cut off before it was finished")
    signature: Signature | None = Field(
        default=None, description="The model's opaque state for this step (Gemini's thought signature), base64"
    )
    spoke_from_ms: int | None = Field(
        default=None, ge=0, description="When the speaker began speaking, in ms from the start of the call"
    )
    spoke_to_ms: int | None = Field(
        default=None, ge=0, description="When the speaker stopped speaking, in ms from the start of the call"
    )

    @model_validator(mode="after")
    def _spoken_in_order(self) -> Self:
        if self.spoke_from_ms is not None and self.spoke_to_ms is not None and self.spoke_to_ms < self.spoke_from_ms:
            raise ValueError("spoke_to_ms is before spoke_from_ms")
        return self


class ToolCallEvent(CallEvent):
    type: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    arguments: dict[str, Any]
    signature: Signature | None = Field(
        default=None, description="The model's opaque state for this step (Gemini's thought signature), base64"
    )
    ran_from_ms: int | None = Field(
        default=None,
        ge=0,
        description="When the model's service announced the call (its run began), in ms from the start of the call",
    )
    ran_to_ms: int | None = Field(
        default=None,
        ge=0,
        description="When its first result came (an async tool's first update), or its cancel, in ms from the start of "
        "the call",
    )

    @model_validator(mode="after")
    def _ran_in_order(self) -> Self:
        if self.ran_from_ms is not None and self.ran_to_ms is not None and self.ran_to_ms < self.ran_from_ms:
            raise ValueError("ran_to_ms is before ran_from_ms")
        return self


class ToolResultEvent(CallEvent):
    type: Literal["tool_result"] = "tool_result"
    call_id: str = Field(description="The id of the tool call it answers")
    ok: bool
    content: str = Field(description="Exactly what the agent's model was given")
    raised: bool | None = Field(
        default=None,
        description="True when the tool raised: the model was given an error, not an answer (a refusal is ok=false "
        "without it)",
    )


class NoteEvent(CallEvent):
    """A message the agent's own code added during the call (a nudge after an empty turn), as its model got it."""

    type: Literal["note"] = "note"
    role: NoteRole
    text: str


Event = Annotated[TurnEvent | ToolCallEvent | ToolResultEvent | NoteEvent, Field(discriminator="type")]


class AudioRef(Model):
    channel: Speaker
    file: str
    sha256: str
    sample_rate: int = Field(gt=0)
    start_offset_ms: int = Field(ge=0)
    track: int | None = Field(default=None, ge=0, description="The channel in a file that holds several")


class Outcome(Model):
    """The agent's own account of the call: a claim, not evidence."""

    label: str
    reason: str | None = None


class CodeSpeech(Model):
    """Words the agent's code said that never entered the model's context (a filler, a greeting): the agent spoke,
    but no step of the model's was it (Milestone 33)."""

    text: str
    spoke_from_ms: int = Field(ge=0, description="When it began, in ms from the start of the call")
    spoke_to_ms: int | None = Field(default=None, ge=0, description="When it ended, in ms from the start of the call")
    interrupted: bool | None = Field(default=None, description="The caller cut in before it was finished")


class CallRecord(Model):
    schema_version: Literal[1]
    call_id: SafeId
    source: Source
    started_at: AwareDatetime
    ended_at: AwareDatetime
    events: list[Event]
    audio: list[AudioRef] = []
    agent_inputs: dict[str, Any] = Field(default={}, description="What the agent was started with; not read here")
    outcome: Outcome | None = None
    gaps: list[str] = Field(default=[], description="What is known to be missing from this record")
    code_speech: list[CodeSpeech] = Field(
        default=[], description="What the agent's code said outside the model's context: never replayed to the model"
    )
    steps_in_order: bool | None = Field(
        default=None,
        description="False: within one reply, the agent's words, tool calls and results may not be in the order the "
        "model took them, so only a reply's first step can be replayed",
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        last: int | None = None
        calls: set[str] = set()
        for i, event in enumerate(self.events):
            if last is not None and event.seq <= last:
                raise ValueError(f"events.{i}.seq: {event.seq} does not come after {last}")
            last = event.seq
            if isinstance(event, ToolCallEvent):
                if event.id in calls:
                    raise ValueError(f"events.{i}.id: {event.id!r} is already used by another tool call")
                calls.add(event.id)
            elif isinstance(event, ToolResultEvent) and event.call_id not in calls:
                raise ValueError(f"events.{i}.call_id: no earlier tool call has the id {event.call_id!r}")
        return self
