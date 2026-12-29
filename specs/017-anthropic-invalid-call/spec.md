# Feature Specification: An Anthropic call with invalid arguments is judged, not retried

**Feature Branch**: `017-anthropic-invalid-call`
**Created**: 2026-12-29
**Status**: Draft (Milestone 17)
**Input**: A limit Milestone 16 wrote down. When the last tool call of an Anthropic reply has arguments that are not
valid JSON, Pipecat's Anthropic service (1.19) raises while parsing them, and the replay is "could not run". Errors
are retried (twice), so a model that asks for a forbidden tool with broken arguments once, and answers in words on
the retry, passes. This is the false pass Milestone 15's review found for the first design, on another service.

## User Scenarios & Testing

### User Story 1 - The call is seen and judged (Priority: P1)

1. **Given** a replay whose Claude model asks for `book_appointment` with `{"day": "Fri` as the reply's last call,
   **When** a `tool_not_called` test on `book_appointment` runs, **Then** it fails: the call is seen by its name, its
   arguments kept as written, and nothing is retried.
2. **Given** any other error of the model (quota, a bad request), **When** the replay runs, **Then** it is "could not
   run", as now.

### Edge Cases

- Invalid arguments with another error in the same replay: "could not run", as now.
- The reply did not stop for its tools: Pipecat parses nothing, so nothing raises (Milestone 16).

## Requirements

- **FR-001**: A replay whose only errors are Pipecat failing to parse the last call of an Anthropic reply that stopped
  for its tools (the error's text is those arguments) is judged on the calls the model streamed (Milestone 15's marker
  for the invalid ones) and its words. A stream broken mid-call is not this (the review).
- **FR-002**: Every other error stays "could not run".
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README's limit no longer lists it.

## Success Criteria

- **SC-001**: Pipecat's real `AnthropicLLMService` streaming an invalid last call: seen, and `tool_not_called` fails
  (a unit test, no network). Against `main`: an error.
- **SC-002**: A model error of another kind: still an error.
- **SC-003**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The parse failure is told by the exception Pipecat attaches to its error (`json.JSONDecodeError`), not by its text.
