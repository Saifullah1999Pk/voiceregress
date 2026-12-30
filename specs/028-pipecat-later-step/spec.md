# Feature Specification: A later step of a reply recorded on Pipecat

**Feature Branch**: `028-pipecat-later-step`
**Created**: 2026-12-30
**Status**: Draft (Milestone 28)
**Input**: The README's "not yet": `draft` refuses a later step of a reply recorded on Pipecat (ADR-09), because Pipecat's
context keeps each parallel tool call as its own message and a reply's words after its calls and their results, so
the record does not say which of the model's responses each step came from. A finding on a call made in the reply's
first response can look like a later step, and the other way round.

## User Scenarios & Testing

### User Story 1 - Draft a later step from a Pipecat call (Priority: P1)

A developer records a Pipecat call in which the agent's second response (after its tools answered) went wrong, and
drafts a test from the finding, as on LiveKit.

1. **Given** a reply whose first response said words and called two tools, and whose second response (after the
   results) failed, **When** the finding is drafted, **Then** the test holds the first response and the results as
   `already_done`, in the order the model saw them on the call, and `verify` judges the second response.
2. **Given** a finding on one of the first response's parallel calls, **Then** it is drafted as the reply's first
   step (nothing already done), and `verify` judges the first response: its words and both calls.
3. **Given** a Pipecat recording without response numbers (older), **Then** `draft` refuses a later step as before.

## Requirements

- **FR-001**: The Pipecat recorder numbers the model's responses (Pipecat's response start frame) and writes, with each
  agent message and tool call, the response it came from: a tool call by its id, the agent's words in the order its
  responses spoke them.
- **FR-002**: Turn and tool-call events take an optional `response` (a number from 1), schema version 1. The importer
  keeps it.
- **FR-003**: When every agent turn and tool call of a reply has a response number, `draft`, `verify` and the recorded
  response use them: the failing step is its response; `already_done` holds the reply's earlier responses and the
  results before the failing one, in the record's order (what the model saw); the step judged on the call is the
  failing response's words and calls. Otherwise the earlier behaviour holds, and a Pipecat record without numbers
  still refuses a later step.
- **FR-004**: The README no longer lists the limit, for recordings made from this release.

## Success Criteria

- **SC-001**: A real Pipecat pipeline (its aggregators, a model that speaks, calls two tools at once, and answers after
  their results; tools that answer): the record's events carry response numbers 1 and 2; a finding in response 2
  drafts with the first response and results as `already_done`, and verifies; one on a parallel call drafts as the
  first step.
- **SC-002**: Records and tests from 0.18.0 behave as before.
