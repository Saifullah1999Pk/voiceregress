# Feature Specification: A tool call AWS Bedrock dropped is not a pass

**Feature Branch**: `018-bedrock-dropped-call`
**Created**: 2026-12-29
**Status**: Draft (Milestone 18)
**Input**: The last tool-call limit in the README (Milestone 15). Pipecat's AWS Bedrock service (1.19) parses each tool
call's arguments when its block ends; when they are not valid JSON it logs an error and leaves the call out. A
`tool_not_called` test on that tool then passes, though the model asked for it.

## User Scenarios & Testing

### User Story 1 - The dropped call is seen (Priority: P1)

1. **Given** a replay whose Bedrock model asks for `book_appointment` with `{"day": "Fri`, **When** a
   `tool_not_called` test on it runs, **Then** it fails: the call is seen by its name, its arguments kept as written.
2. **Given** valid arguments, **When** the test runs, **Then** the call is seen once, as before.

### Edge Cases

- Pipecat's placeholder tool: when the conversation holds tool messages but the agent offers no tools, Pipecat sends
  a `no_operation` tool and ignores every call of that reply. Those calls are not seen either.
- Words and reasoning around the calls: unchanged.

## Requirements

- **FR-001**: On Pipecat's Bedrock service every tool call the model streamed is in the replay's observation, also
  one Pipecat dropped, with its name and its arguments (Milestone 15's marker when they are not a JSON object).
- **FR-002**: The calls of a reply Pipecat ignores (the agent offers no tools: the placeholder) are not seen, nor a
  call whose block never ended (the review).
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README no longer lists Bedrock as a limit.

## Success Criteria

- **SC-001**: Pipecat's real `AWSBedrockLLMService` fed a stream with an invalid and a valid call: both seen, and
  `tool_not_called` on the invalid one fails (a unit test, no network). Against `main`: only the valid one is seen.
- **SC-002**: The placeholder tool's reply: no calls.
- **SC-003**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The AWS SDK (`aiobotocore`) joins the development dependencies only, through Pipecat's `aws` extra.
