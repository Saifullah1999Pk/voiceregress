# Feature Specification: The mute during tool calls, in a Pipecat barge-in test

**Feature Branch**: `031-tool-call-mute`
**Created**: 2026-12-31
**Status**: Draft (Milestone 31)
**Input**: The README's "not yet" list: a Pipecat barge-in test does not replay a mute during the agent's tool calls
(`FunctionCallUserMuteStrategy`), a common setting: the agent says "let me check" and the caller's words while the
tool runs are dropped. The strategy follows `FunctionCallsStartedFrame` and each call's `FunctionCallResultFrame` or
`FunctionCallCancelFrame`, which the model's service sends both ways. A Pipecat record does not say when a tool ran:
a call's time is when it reached the context, and a result's when its placeholder did.

## User Scenarios & Testing

### User Story 1 - A caller who talks while a tool runs (Priority: P1)

A developer's Pipecat agent mutes the caller during tool calls. A caller said "and for four people" while the agent
looked up a table; the agent never got it. A barge-in test drafted from that line replays the tool's run at its
recorded time, and fails, saying what was heard; without the mute it passes.

## Requirements

- **FR-001**: The Pipecat recorder notes when each tool call was announced (`FunctionCallsStartedFrame`) and when its
  result or cancel came, and writes both with the call's result. The importer gives the tool call `ran_from_ms` and
  `ran_to_ms` (ms from the call's start, optional; a run with an end before its start is refused, one off the call's
  clock left out, as speaking times are).
- **FR-002**: A barge-in test takes `tool_runs` (spans from the clip's start, which may begin before it at 0 and run
  past its end); `draft-audio --over-agent` writes the runs that overlap the clip, with the agent's speech kept at
  most as far past the clip.
- **FR-003**: The Pipecat replay announces a call at each run's start and gives its result at its end, upstream, as
  the model's service does. The LiveKit replay leaves them (LiveKit has no such mute).
- **FR-004**: README, ADR-12 amendment, the schemas.

## Success Criteria

- **SC-001**: On a real Pipecat pipeline, a test whose line was said during a tool run fails with
  `FunctionCallUserMuteStrategy` and passes without it.
- **SC-002**: A recorded Pipecat call's tool calls carry the times they ran, about the tool's own time apart.

## Assumptions

- A call with no result (the call ended first) has no run times and is not replayed.

## Review

0 critical, 1 important, 7 minor. The replay matched Pipecat 1.17 and 1.19: the recorded times were 2 to 5 ms from
when the mute turned on and off on a live pipeline, also for an async tool whose first update ends it. Fixed: the
tests now catch the cancel, the first result, the clock check, the clip's start and runs over before it, and a run in
the middle of the line (they caught 1 of 7 breakages before); a run off the call's clock gets a gap note; the draft
takes the runs on the window the agent's speech is on; the descriptions say what the times are. Documented: a tool
still running at the call's end is not replayed; a cancel the caller's interruption caused is replayed as it came.
