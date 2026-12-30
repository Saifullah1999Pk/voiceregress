# Feature Specification: Replay a barge-in

**Feature Branch**: `026-barge-in`
**Created**: 2026-12-30
**Status**: Draft (Milestone 26)
**Input**: Milestone 25's scripted calls lost the caller's first words whenever they spoke over the agent (6 of 6
calls), though the agent's recogniser heard the same audio alone. An audio test plays a clip into the recogniser
with no agent speaking, so it passes. A spike (research.md) replayed the call's caller audio into a LiveKit session
with no room, with the agent speaking at its recorded times: the words were lost again ("Con, how can I help you?");
with the agent silent they were heard ("Hello, Bandu Khan. How can I help you?").

## User Scenarios & Testing

### User Story 1 - A test that talks over the agent (Priority: P1)

A developer drafts a test from a caller line spoken while the agent was speaking. A run plays the caller's audio into
the agent's own session (its recogniser, voice detection and interruption settings) at the speed of speech, while
the agent "speaks" when it spoke on the call, and judges what the session transcribed.

1. **Given** a session that loses words spoken over the agent, **When** the test runs, **Then** it fails, saying
   what the session heard.
2. **Given** a session fixed to keep them, **Then** it passes.
3. **Given** a recogniser or session that cannot run, **Then** the test could not run.

### User Story 2 - Draft and approve (Priority: P1)

`draft-audio ... --over-agent` writes such a test from a recording with speaking times; `verify` judges the line as
the call heard it; `approve` needs `--listened`.

## Requirements

- **FR-001**: A test case in mode `barge_in`, schema version 1: a clip, one caller line (what the caller really
  said), `agent_speech` (when the agent spoke, in ms from the start of the clip: at least one span, each with a start
  before its end), and only the checks `heard` and `heard_number`. It takes no `already_done`.
- **FR-002**: A run builds the project's session (`session:` in the configuration: a function of the call's inputs
  and start time returning a LiveKit `AgentSession`), starts it with an agent of voiceregress's that never answers,
  plays the clip into it in real time, and has the agent speak silence for each span of `agent_speech` at its time.
  What was heard is the session's final transcripts of the caller, in order. The agent's model is never called.
- **FR-003**: A recogniser error, a session that cannot be built or started, or no final transcript within
  `timeout` after the clip: could not run. Heard nothing: a failure. These tests run one at a time.
- **FR-004**: `draft-audio ... --over-agent` cuts the clip from 300 ms before the agent's turns that overlap the line
  (or the line's start, if earlier) to 500 ms after the line, writes the agent's spoken spans inside it, and whether
  how long before the clip the agent first spoke in the call (`agent_first_spoke_before_ms`: LiveKit's
  echo-cancellation warm-up runs from then, and the replay starts it as long before the clip). It needs
  the line's and the agent's speaking times (a LiveKit recording imported by 0.16 or later); without them it is
  refused, saying why.
- **FR-005**: `verify` judges the line as heard on the call; `approve` needs `--listened`; `run` reports barge-in
  tests apart. On Pipecat the mode could not run (LiveKit only, for now). An older release refuses the mode.
- **FR-006**: README, ADR-12. Transcript, audio and audio-then-agent tests unchanged.

## Success Criteria

- **SC-001**: On the scripted call of Milestone 25, a barge-in test drafted from the caller's first line fails on
  order-agent's session (the words lost), live, with the agent's real recogniser.
- **SC-002**: The same test with the agent's speech removed by hand passes (the recogniser hears them), showing the
  test detects the session's loss, not the recogniser's.
- **SC-003**: The driver, with LiveKit's real session and a fake recogniser (no network): plays the clip, the agent
  speaks at its times (the session reports speaking then), finals become what was heard, errors could not run.

## Assumptions

- The session's own model, voice and tools are not used: only how it listens while the agent speaks.
- The agent's recorded speech is played as silence of the same length: the session reacts to its speaking, not to
  its words (the spike shows this is enough to lose the words).
