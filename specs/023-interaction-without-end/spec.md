# Feature Specification: An interaction whose stream never says it ended could not run

**Feature Branch**: `023-interaction-without-end`
**Created**: 2026-12-30
**Status**: Draft (Milestone 23)
**Input**: A limit Milestone 22's review left in the README. Pipecat's Google interactions service reads a stream of
events; the last, `interaction.completed`, says how the interaction ended. When the stream stops before it (a step
still open, or only a status update), Pipecat raises nothing and logs nothing: the replay judged what arrived, so a
call still open was not seen and a `tool_not_called` test could pass, and a reply with no words failed as "said
nothing".

## User Scenarios & Testing

### User Story 1 - It could not run (Priority: P1)

1. **Given** an interactions replay whose stream gives a call's start and arguments and then stops, **When** the test
   runs, **Then** it could not run, saying the interaction's end never came.
2. **Given** a stream that ends with `interaction.completed`, **Then** it is judged as before.

## Requirements

- **FR-001**: On Pipecat's Google interactions service, a replay whose stream gave events but no
  `interaction.completed` could not run, naming it.
- **FR-002**: Streams that end with `interaction.completed`, and other services, are unchanged.
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README no longer lists the limit.

## Success Criteria

- **SC-001**: Pipecat's real `GoogleInteractionsLLMService` fed events with no end: could not run; with the end:
  judged (unit tests, no network).
- **SC-002**: `git diff` of schema, evaluation and regression over this milestone is empty.
