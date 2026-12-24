# Feature Specification: Messages the agent's own code adds

**Feature Branch**: `007-code-notes` (stacked on `006-later-step`)
**Created**: 2026-12-23
**Status**: Done, released in 0.2.0 (Milestone 7). SC-001 to SC-003 met (research.md); re-checked 2026-12-24 (T007-T011)
**Input**: Milestone 6's proof did not replay: order-agent's code tells the model "You said nothing. Continue the call"
after an empty turn, and neither its reports nor voiceregress keep that message. The recording reader drops such
messages (since Milestone 6 it names them as a gap); a test has no step for them, so a failure right after one never
comes back.

## User Scenarios & Testing

### User Story 1 - Keep them in the record (Priority: P1)

1. **Given** a recording (LiveKit or Pipecat) in which the agent's code added a message mid-call, **When** it is
   imported, **Then** the call record holds it, in place, as a note with its role (developer or system), and no gap
   is named for it. The instructions before the first line stay out, as today.

### User Story 2 - Replay the step after one (Priority: P1)

1. **Given** a failure that follows a note, **When** it is drafted, **Then** the test holds the note where it was, and
   the replay gives it to the model in its role before judging the step that answered it.
2. **Given** a note in the history of any test, **Then** the replay sends it too, in its place.

### User Story 3 - Prove it on an agent (Priority: P1)

1. **Given** the clinic example, whose code adds a message when the caller goes quiet, and a made-up failure in the
   step that answers that message, **When** the path runs (record, import, check, draft, verify, approve), **Then** the
   test fails on the unfixed agent in most of 10 runs and passes 10 of 10 after the fix.

### Edge Cases

- A note right after the caller's lines, before the agent spoke; two notes in a row; a note between a tool's result and
  the next step.
- A note in a reply that already called tools: it belongs to what the agent already did.
- Tests and records written before this milestone: read, run and approved exactly as before.

## Requirements

- **FR-001**: Schema version stays 1. A note is a new kind of event and of step: a release that does not know it
  refuses the file by naming the kind (ADR-07); every existing test keeps its content hash.
- **FR-002**: A note carries its text and its role, developer or system; nothing else is guessed.
- **FR-003**: The replay never runs a tool (as before); unit tests use no network and no model.
- **FR-004**: The LiveKit recorder also writes the messages the agent's code puts in the agent's own conversation
  (LiveKit's `update_chat_ctx`), which never reach the session's history or its events.
- **FR-005** (found in T004): a model's opaque reasoning state for a step (Gemini 3's thought signature) is recorded
  with that step and sent back on replay; without it the model is in a different state and the call's decision does not
  come back (research.md: 10 of 10 with, 0 of 10 without). Where none was recorded, Google's placeholder stays.

## Success Criteria

- **SC-001**: A recording with a mid-call message imports with it as a note and without the gap.
- **SC-002**: The clinic failure: the unfixed agent fails its approved test in most of 10 runs; the fixed agent passes
  10 of 10.
- **SC-003**: Every test written before this milestone keeps its content hash.

## Assumptions

- Pipecat's recorder already saves these messages (they are in the model's context); the reader dropped them.
- LiveKit's does not: a message added with `update_chat_ctx` (order-agent's nudge, checked in LiveKit 1.9.1's source)
  is only in the agent's own conversation, so the recorder must read it from there.
- order-agent's exported reports do not hold its nudges; that is order-agent's report, not this milestone.
