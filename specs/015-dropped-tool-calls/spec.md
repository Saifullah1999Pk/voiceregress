# Feature Specification: A tool call Pipecat dropped is not a pass

**Feature Branch**: `015-dropped-tool-calls`
**Created**: 2026-12-29
**Status**: Draft (Milestone 15)
**Input**: A limit in the README since Milestone 5 ([research](../005-pipecat/research.md)). When a model asks for a
tool call whose arguments are not valid JSON, Pipecat's OpenAI-style services (24 services built on its OpenAI base)
and its AWS Bedrock service drop the call and only log it. In a replay voiceregress then sees no tool call. Measured
on 2026-12-29 with Pipecat 1.19.0: a real `OpenAILLMService` whose stream asks for `book_appointment` with the
arguments `{"day": "Fri` gave no error, no tool call and no words. A `tool_not_called` test on `book_appointment`
passes on it, though the model asked for that very tool. A passing test that should not pass is the worst result a
regression tool can give.

## User Scenarios & Testing

### User Story 1 - A dropped call is seen (Priority: P1)

A team's Pipecat agent uses an OpenAI-style model. In a replay the model asks for `book_appointment` with arguments
that are not valid JSON.

1. **Given** that replay, **When** a `tool_not_called` test on `book_appointment` runs, **Then** it fails: the call
   is seen by its name, its arguments kept as the model wrote them.
2. **Given** the same model asking with valid arguments, **When** the test runs, **Then** the call is seen and judged
   as before.

### User Story 2 - What Pipecat dropped in other ways is seen too (Priority: P2)

1. **Given** two tool calls in one streamed chunk (Pipecat reads the first), or a call SambaNova skips for its empty
   arguments, **When** the replay runs, **Then** both calls are seen.
2. **Given** arguments that are valid JSON but not an object (`"x"`, `5`, a list), **When** the replay runs, **Then**
   the run does not crash and they are kept as written, not turned into an object.

### Edge Cases

- Repeated replays at the same time: each sees its own model's stream.
- A service that keeps a call with bad arguments (OpenAI Responses, Google interactions): seen as now.
- AWS Bedrock (its own stream; it only logs the drop) and Anthropic's tool calls before the last one in a reply: not
  seen, written down in the README as limits.
- Audio replays: no model runs in them; unchanged.

## Requirements

- **FR-001**: On Pipecat's OpenAI-style services, every tool call the model streamed is in the replay's observation,
  also when Pipecat dropped it, with its name, and its arguments as an object, or kept as written under
  `(arguments not a JSON object)` when they are not one.
- **FR-002**: Arguments that are valid JSON but not an object are kept the same way, on every service.
- **FR-003**: Replays with no such call are unchanged, and the model's stream is opened and closed as Pipecat does.
- **FR-004**: No change to the schema, the test files, evaluation or regression.
- **FR-005**: The README replaces the limit with the services still not covered.

## Success Criteria

- **SC-001**: A real Pipecat OpenAI service fed a stream with invalid arguments: the call is seen and a
  `tool_not_called` test fails; with valid arguments, the call is seen once (a unit test, no network).
- **SC-002**: Two calls in one chunk, SambaNova's empty arguments, and non-object arguments: seen, kept, no crash.
- **SC-003**: Two replays at once: each keeps its own calls.
- **SC-004**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The first build made a dropped call "could not run" by watching Pipecat's log. The review showed that is retried
  until the model asks well (so a drop can still pass), that two services log the same words but keep the call, and
  that agent code calling `logger.remove()` broke it. Reading the model's stream has none of these problems, and gives
  the tool's name, which the log does not.
- Recording a live call (the Pipecat recorder) has the same blind spot. It is not covered here: a live call's gap is
  for the team to read, and a replay's pass is what a team trusts.
