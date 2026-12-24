# Feature Specification: Original-audio replay on Pipecat

**Feature Branch**: `008-pipecat-audio` (stacked on `007-code-notes`)
**Created**: 2026-12-23
**Status**: Done, released in 0.2.0 (Milestone 8). SC-001 to SC-003 met (research.md); re-checked 2026-12-24 (T005-T010)
**Input**: the project spec's phase 3, "the same tests run against a Pipecat agent". Audio tests run only on LiveKit
today: `run` refuses them when the project's driver is Pipecat.

## User Scenarios & Testing

### User Story 1 - An audio test on a Pipecat agent (Priority: P1)

1. **Given** an approved audio test and a Pipecat project whose recogniser target builds the agent's own speech
   recogniser, **When** it runs, **Then** the caller's clip is played into that recogniser as a call would play it, and
   the words and numbers it heard are judged, as on LiveKit.
2. A recogniser that waits for the end of the caller's speech (Whisper) is told where the speech starts and ends; one
   that streams gives its final words. A recogniser that fails, or gives no final words in time, is "could not run".

### User Story 2 - Prove it on a real mishearing (Priority: P1)

1. **Given** Saif's two approved audio tests from the 18 December call ("chicken tikka", "chicken karahi only") and
   order-agent's Pipecat head with its local recogniser, **When** they run on a weaker and on the call's own recogniser
   setting, **Then** the result of each is measured over 10 runs and recorded, pass or fail.

### Edge Cases

- A clip that ends in speech, a clip of silence, a clip at a rate the recogniser does not take.
- A recogniser that answers with several finals for one clip, or only after a long pause.
- The same test file runs on LiveKit and on Pipecat with only the project's configuration changed.

## Requirements

- **FR-001**: No change to `schema`, `store`, `evaluation` or `regression`; the test files are the same.
- **FR-002**: Free and offline in its proof; unit tests use no network and no model.
- **FR-003**: Nothing of the agent but its recogniser runs.

## Success Criteria

- **SC-001**: An approved audio test runs on Pipecat and gives the same kind of result as on LiveKit: passed, failed
  with what was heard, or could not run with why.
- **SC-002**: The two real tests measured on two recogniser settings, 10 runs each, numbers recorded.
- **SC-003**: `git diff` of `src/voiceregress/{schema,store,evaluation,regression}` over this milestone is empty.

## Assumptions

- order-agent's Pipecat head uses local Whisper; its notes say the "small" model heard Saif's voice far better than
  "base" (2026-12-06). If neither setting mishears the clips, that is recorded as the result.
