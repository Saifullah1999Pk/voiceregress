# Feature Specification: A reply the model never finished could not run

**Feature Branch**: `022-unfinished-replies`
**Created**: 2026-12-29
**Status**: Draft (Milestone 22)
**Input**: The limit Milestone 21's review found. On Pipecat, Gemini (`GoogleLLMService`) can stop for a malformed
function call, an unexpected tool call, too many tool calls, a malformed response or the token limit, and Google's
interactions service can end an interaction incomplete, failed or cancelled with a call still open. Pipecat only logs
these. The replay then judges a reply with no call: a `tool_not_called` test passes, though the model may have been
asking for that very tool, and words cut off are judged as if whole.

## User Scenarios & Testing

### User Story 1 - It could not run, and says why (Priority: P1)

1. **Given** a replay whose Gemini model stops with `MALFORMED_FUNCTION_CALL`, **When** the test runs, **Then** it
   could not run (exit 2), naming the reason.
2. **Given** a Google interactions reply that ends `incomplete` or `failed`, **Then** the same.
3. **Given** a reply that stops normally, or for safety (the agent really says nothing then too), **Then** it is
   judged as before.

## Requirements

- **FR-001**: On Pipecat, a replay whose model reply never finished is "could not run", naming the reason: Gemini
  stopping for anything but a normal end or a withheld reply, a Google interaction ending other than `completed` or
  `requires_action`, a reply cut off at a limit on OpenAI-style, Anthropic or Bedrock services, or a stream that broke
  off (widened after the review).
- **FR-002**: Other stops (normal, safety, recitation) are judged as before.
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README's limit is replaced by what happens.

## Success Criteria

- **SC-001**: Pipecat's real `GoogleLLMService` fed a chunk ending `MALFORMED_FUNCTION_CALL`: could not run; ending
  `STOP` with words: judged (a unit test, no network).
- **SC-002**: Pipecat's real `GoogleInteractionsLLMService` fed an open call and `incomplete`: could not run.
- **SC-003**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- A reply that never finished cannot be judged: what the model was asking for is unknown. "Could not run" is retried,
  as any error; a model that keeps failing so shows it in every repetition.
