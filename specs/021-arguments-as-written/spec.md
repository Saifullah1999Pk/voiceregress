# Feature Specification: A tool call's invalid arguments kept as written

**Feature Branch**: `021-arguments-as-written`
**Created**: 2026-12-29
**Status**: Draft (Milestone 21)
**Input**: The last tool-call limit in the README (Milestones 15-18). Pipecat's OpenAI Responses services (HTTP and
WebSocket, and Perplexity's, built on them) replace a tool call's arguments with `{}` when they are not valid JSON,
and Google's interactions service with the call's first arguments; both only log it. The call is seen, but not what
the model wrote: an `argument_said` check finds no argument, and a plain `tool_called` passes on a call whose
arguments could not be read.

## User Scenarios & Testing

### User Story 1 - The arguments are kept as the model wrote them (Priority: P1)

1. **Given** a replay whose Responses model asks for `book_appointment` with `{"day": "Fri`, **When** the replay
   runs, **Then** the call is seen with `(arguments not a JSON object)` holding `{"day": "Fri`, as on every other
   service (Milestone 15).
2. **Given** the same on Google's interactions service, **Then** the same.
3. **Given** valid arguments, **Then** unchanged.

## Requirements

- **FR-001**: On Pipecat's OpenAI Responses services and Google's interactions service, a tool call whose arguments
  are not valid JSON keeps them as written under `(arguments not a JSON object)`.
- **FR-002**: Valid arguments, and other services, are unchanged.
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README no longer lists the limit, and names the calls that still vanish (the review).

## Success Criteria

- **SC-001**: Pipecat's real `OpenAIResponsesHttpLLMService` fed a stream with invalid arguments: the call keeps them
  (a unit test, no network); with valid ones, unchanged.
- **SC-002**: Pipecat's real `GoogleInteractionsLLMService`'s own conversion of an invalid call: kept.
- **SC-003**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The conversion methods (`_process_function_calls`, `_function_call`) are where the arguments are replaced; wrapping
  them on the agent's own service, as earlier milestones wrap stream methods, keeps the raw text.
