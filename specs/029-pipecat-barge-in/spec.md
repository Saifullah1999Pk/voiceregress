# Feature Specification: Replay a barge-in on Pipecat

**Feature Branch**: `029-pipecat-barge-in`
**Created**: 2026-12-30
**Status**: Draft (Milestone 29)
**Input**: The README's "not yet" list: barge-in tests (Milestone 26) replay into a LiveKit session only, and
`draft-audio --over-agent` refuses a Pipecat call, though Pipecat recordings have speaking times since 0.18.0. Pipecat
loses words said over the agent in its own way: the user aggregator's mute strategies (`user_mute_strategies`) drop
the caller's audio, voice-activity signals and transcripts while they mute (while the agent speaks, during its first
speech, until its first speech ends, during a tool call). The recogniser in front of the aggregator still hears them,
so an audio test passes. A spike (research.md) replayed a spoken line through Whisper and a real Pipecat user
aggregator with the agent "speaking" at set times: with a mute while the agent speaks, nothing reached the
conversation; with a mute until the agent's first speech ends, the first half of the line was lost when that speech
was in the clip, and nothing was lost when it came before the clip.

## User Scenarios & Testing

### User Story 1 - A test that talks over a Pipecat agent (Priority: P1)

A developer whose agent runs on Pipecat drafts a test from a caller line spoken while the agent was speaking. A run
plays the caller's audio through the agent's own recogniser and user aggregator (its voice detection, turn and mute
settings) at the speed of speech, while the agent "speaks" when it spoke on the call, and judges what reached the
conversation.

1. **Given** an aggregator that mutes the caller while the agent speaks, **When** the test runs, **Then** it fails,
   saying what was heard (nothing, or the words after the mute).
2. **Given** the mute removed, **Then** it passes.
3. **Given** a recogniser that fails, or a session function that cannot build the processors, **Then** the test
   could not run, saying why.

### User Story 2 - Draft from a Pipecat recording (Priority: P1)

`draft-audio ... --over-agent` writes such a test from a Pipecat recording with speaking times, as from a LiveKit
one; `verify` judges the line as the call heard it; `approve` needs `--listened`.

## Requirements

- **FR-001**: On Pipecat, `session:` names a function of the call's inputs and start time returning the call's
  processors from after the input transport up to and including its user aggregator, in order, built new on each
  call: at least a recogniser (`STTService`) and, last, an `LLMUserAggregator` (for example
  `[stt, pair.user()]`). Anything else is refused before the run, saying why.
- **FR-002**: A run plays the clip through those processors as 20 ms frames at the speed of speech, at the clip's
  sample rate. After the aggregator, the agent "speaks" each span of `agent_speech` at its time, with the frames
  Pipecat's output transport sends (`BotStartedSpeakingFrame`, `BotSpeakingFrame` every 200 ms,
  `BotStoppedSpeakingFrame`) upstream, as the output transport sends them to the processors before it. When the agent had spoken before the clip
  (`agent_first_spoke_before_ms` set), it speaks a moment first, so a mute of the agent's first speech is as it was
  at the clip. No model, voice or tool of the agent's is used.
- **FR-003**: What was heard is the text of the caller's messages the aggregator writes to its conversation during
  the run, in order, joined. The run ends after the clip once no caller turn is open and nothing has happened for a
  short quiet. An error frame, a function that fails, or a caller turn still open `timeout` seconds after the clip:
  could not run. Nothing heard: a failure (as on LiveKit, an audio test of the same clip tells a deaf recogniser
  apart).
- **FR-004**: `draft-audio ... --over-agent` drafts a barge-in test from a Pipecat recording with speaking times
  (recorded by 0.18 or later), with the same clip window, spans and `agent_first_spoke_before_ms` as on LiveKit; a
  record without them is refused, saying why.
- **FR-005**: `run` builds this driver for barge-in tests when the configuration's driver is `pipecat`. Tool-call
  mutes are not replayed (the agent's tool calls are not); the README says so. LiveKit barge-in tests, and every
  other mode, are unchanged.
- **FR-006**: README, ADR-12 amendment, `specs/README.md` row.

## Success Criteria

- **SC-001**: On a real Pipecat pipeline (its own user aggregator and voice detection, a recogniser faked), a test
  over the agent fails with a mute while the agent speaks and passes without it; a mute of the agent's first speech
  loses the words when that speech is in the clip and keeps them when it came before.
- **SC-002**: The same, measured with Whisper on the spoken line of the spike, free and offline.
- **SC-003**: A test from a Pipecat recording drafts, verifies against the call, and runs.

## Assumptions

- Pipecat 1.17 to 1.x. In 1.17 the aggregator runs voice detection only when given one; the session function builds
  the aggregator as the call did.
- The caller's frames reach the recogniser as on the call: processors before the recogniser that the call had (an
  audio filter) are the function's to include.
