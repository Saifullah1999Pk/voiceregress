# Feature Specification: Every tool call of an Anthropic reply

**Feature Branch**: `016-parallel-calls`
**Created**: 2026-12-29
**Status**: Draft (Milestone 16)
**Input**: A limit Milestone 15's review found. Pipecat's Anthropic service (`services/anthropic/llm.py`, Pipecat 1.19)
keeps one `tool_use` block per reply: each new block replaces the last, and only the last becomes a tool call. When a
Claude model asks for two tools in one reply, which it often does, the first is gone with no log. A `tool_not_called`
test on the first tool then passes, though the model asked for it.

## User Scenarios & Testing

### User Story 1 - Each tool the model asked for is seen (Priority: P1)

A team's Pipecat agent runs on Claude. In a replay the model asks for `book_appointment` and `check_availability` in
one reply.

1. **Given** that replay, **When** a `tool_not_called` test on `book_appointment` runs, **Then** it fails.
2. **Given** a reply with one call, **When** the test runs, **Then** it is seen once, as before.

### Edge Cases

- A call whose arguments are not valid JSON: Pipecat raises on it, so the replay is "could not run", as now.
- Words and thinking around the calls: unchanged.
- Other services: unchanged (Milestone 15 covers the OpenAI-style ones).

## Requirements

- **FR-001**: On Pipecat's Anthropic service, every `tool_use` block the model streamed in a reply is in the replay's
  observation, with its name and arguments, also those Pipecat left out.
- **FR-002**: A call Pipecat handed on is not counted twice; the model's stream is used as Pipecat uses it, and a
  reply's calls count only when it stopped for them (`tool_use`), as Pipecat runs them only then (the review).
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README's limit names only what is still not seen.

## Success Criteria

- **SC-001**: Pipecat's real `AnthropicLLMService` fed a stream with two `tool_use` blocks: both seen, and a
  `tool_not_called` test on the first fails (a unit test, no network). Against `main`: only the second is seen.
- **SC-002**: With one block: seen once.
- **SC-003**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The Anthropic SDK is added to the development dependencies only (through Pipecat's `anthropic` extra), so that the
  test runs Pipecat's real service. Users' installs do not change.
