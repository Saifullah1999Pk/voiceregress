# Feature Specification: Replay a later step of a reply

**Feature Branch**: `006-later-step`
**Created**: 2026-12-22
**Status**: Done, released in 0.2.0 (Milestone 6, after the first release). SC-001 and SC-003 met; SC-002 not met: the two failures tried do not replay from their reports (research.md); re-checked 2026-12-24 (T006-T011)
**Input**: `draft` refuses a failure that comes after a tool's result in the same reply. On order-agent's 224 saved
conversations that is 20 of 163 findings, and 4 of the 7 `total-again` ones: the agent asks for a total right after a
tool told it the total.

## User Scenarios & Testing

### User Story 1 - Draft a failure that comes after a tool's result (Priority: P1)

1. **Given** a finding the agent made after one or more of its own tool calls came back, since the caller's last line,
   **When** the user drafts it, **Then** the test holds the conversation, the caller's lines, and what the agent had
   already done since then (its words, tool calls and their recorded results), and judges the step after them.
2. **Given** such a test, **When** it is verified, **Then** it fails on the recorded call's own step after those
   results, and not on anything else the agent did.

### User Story 2 - Run it on either framework (Priority: P1)

1. **Given** a later-step test, **When** it runs on LiveKit or Pipecat, **Then** the agent's own model gets everything
   up to the last recorded result and its next step is judged. No tool runs.

### Edge Cases

- Several tool calls in one step (in parallel), all answered before the failure.
- A tool call still waiting for its result when the failure happened: refused, with the reason.
- A result of a call made before the caller spoke: still refused, as today.
- The agent spoke, then called a tool, then failed: its words before the tool call are part of what it already did.
- Tests written before this milestone: read, run and approved exactly as before.

## Requirements

- **FR-001**: The new part of a test is optional; schema version stays 1, and a test without it has the same content
  hash as before (approvals stay valid).
- **FR-002**: A test is refused if what the agent already did holds a caller line, does not end with a tool's result (or,
  since Milestone 7, a note of the agent's code), or
  has a call without a result or a result without a call.
- **FR-003**: The replay never runs a tool (as before).
- **FR-004**: Unit tests use no network and no model.

## Success Criteria

- **SC-001**: On the same 224 conversations, `draft` refuses none of the 20 for being in a later step.
- **SC-002**: One of them, imported, drafted and verified with the commands alone, fails on the agent of its time in
  most of 10 runs; today's agent is measured on it the same way and the number recorded, pass or fail.
- **SC-003**: Every test written before this milestone keeps its content hash.

## Assumptions

- A model asked for its next step with a conversation that ends in a tool's result answers as it did on the call: this
  is how both frameworks call it after a tool.
- Only the failing step is judged; the earlier steps of the reply are taken as they were recorded.
