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

### User Story 1 - A dropped call is "could not run", not a pass (Priority: P1)

A team's Pipecat agent uses an OpenAI-style model. In a replay the model asks for a tool with arguments that are not
valid JSON.

1. **Given** that replay, **When** the test runs, **Then** the run is "could not run" (exit 2). The reason says the
   model asked for a tool call whose arguments were not valid JSON, and that Pipecat dropped it. It shows the start of
   those arguments.
2. **Given** the same model asking with valid arguments, **When** the test runs, **Then** the call is seen and judged
   as before.

### User Story 2 - One replay's dropped call is its own (Priority: P1)

1. **Given** a test repeated at the same time (`--repeat`), **When** one repetition's call is dropped, **Then** only
   that repetition is "could not run"; the others are judged as usual.

### Edge Cases

- AWS Bedrock logs the drop as an error, in other words: seen too.
- A service that keeps a call with bad arguments (Google's interactions service keeps the call's first arguments):
  its call is seen and judged, as now.
- Other warnings and errors in Pipecat's log: not this; unchanged.
- A dropped call next to a valid one in the same reply: "could not run", since what the model asked for is not all
  known.
- Audio replays: no model runs in them; unchanged.

## Requirements

- **FR-001**: On Pipecat, a replay in which the agent's model asked for a tool call that Pipecat dropped because its
  arguments were not valid JSON is an error ("could not run"), with that reason and the start of the arguments.
- **FR-002**: Only the replay whose model asked is affected, also when replays run at the same time.
- **FR-003**: Replays without such a drop are unchanged.
- **FR-004**: No change to the schema, the test files, evaluation or regression.
- **FR-005**: The README no longer lists this as a limit; it says what happens instead.

## Success Criteria

- **SC-001**: A real Pipecat OpenAI service fed a stream with invalid arguments: "could not run" with the reason; with
  valid arguments, the call is seen (a unit test, no network).
- **SC-002**: The same for AWS Bedrock's log, by its message.
- **SC-003**: Two replays at once, one dropped and one not: only the first is "could not run".
- **SC-004**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The only sign of the drop is Pipecat's log line; its wording is checked by a test against the installed Pipecat, so
  an upgrade that changes it fails that test rather than letting passes through silently.
- Recording a live call (the Pipecat recorder) has the same blind spot. It is not covered here: a live call's gap is
  for the team to read, and a replay's pass is what a team trusts.
