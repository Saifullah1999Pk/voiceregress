# Feature Specification: Show interruptions and timing

**Feature Branch**: `025-show-timing`
**Created**: 2026-12-30
**Status**: Draft (Milestone 25)
**Input**: The README's "What it does not do yet": show interruptions or timing. A scripted LiveKit call in which the
restaurant talked over the agent (research.md) showed what a record loses today: the agent was cut off twice, once
while giving its address; the caller's first words over the agent never reached the transcript; replies came 2.5
to 4.9 s after the caller stopped. The record keeps only an `interrupted` flag, and no command shows a whole call.
LiveKit's session report gives each message when its speaker started and stopped speaking. The same call also
crashed the agent process once, in LiveKit's resampler, which the recorder can make likelier.

## User Scenarios & Testing

### User Story 1 - See where a call went wrong in time (Priority: P1)

A developer imports a LiveKit recording and runs `show` on it: every event with when it was spoken, how long the
agent took to answer, and where the agent was cut off and how far into its turn.

1. **Given** a recording whose messages carry speaking times, **When** it is imported, **Then** each turn keeps
   when its speech began and ended.
2. **Given** that call, **When** `show` runs, **Then** each agent turn after a caller turn says how long the reply
   took, and a cut-off agent turn says when the caller started speaking into it.
3. **Given** a record without times (older recordings, Pipecat, a call file), **Then** `show` lists the events
   without times, and nothing else changes.

### User Story 2 - A summary in `check` (Priority: P2)

`check` adds one line when the call has times: how many replies, the slowest and where, and the events where the
agent was cut off.

### User Story 3 - The recorder does not make calls crash (Priority: P1)

A LiveKit agent process that records calls warms LiveKit's resampler before calls start, so two first resamplers at
once cannot abort the process.

## Requirements

- **FR-001**: A turn event takes two optional fields, `spoke_from_ms` and `spoke_to_ms`: when its speaker began and
  stopped speaking, in ms from the start of the call. Both at least 0, and the end not before the beginning. Schema
  version 1; records without them are unchanged.
- **FR-002**: The LiveKit importer fills them from a message's `metrics` (`started_speaking_at`,
  `stopped_speaking_at`). Missing, not a number, or ending before it begins: left out. The call starts at the
  earliest of its items and speaking times, so no time is negative.
- **FR-003**: `show <call_id>` lists every event in order, with its time range when known. An agent turn right after
  a caller turn (tool calls between them allowed) says how long after the caller stopped it began. An interrupted
  agent turn says how far into it the caller began speaking, when known.
- **FR-004**: `check` prints a timing line when any turn has times: the number of replies measured, the slowest
  (seconds, event), and the events where the agent was cut off. Nothing when no turn has times.
- **FR-005**: `voiceregress.adapters.livekit.recorder.warm_up()` runs one resampler conversion; `record()` calls it
  first. A failure is logged, never raised. The README tells LiveKit users to call it when the worker starts.
- **FR-006**: Test cases, drafting, replay and judging are unchanged. The README lists interruptions and timing as
  shown, not replayed, and Pipecat records as having no times yet.

## Success Criteria

- **SC-001**: The scripted interruption call (research.md), imported: its turns carry times; `show` gives its replies
  (2.5 s, 4.9 s) and the two cut-off turns with how far in the caller began.
- **SC-002**: Records and tests from 0.15.0 import, check, draft and run as before (the existing suite unchanged).
- **SC-003**: The scripted call made again with an agent that calls `warm_up()` at start: no crash (5 calls).

## Assumptions

- LiveKit's message metrics are the only source of times for now; Pipecat recordings get them in a later milestone.
- A time is shown as LiveKit measured it; for a cut-off turn its stop time may be later than the cut.
