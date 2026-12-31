# Feature Specification: Original-audio replay

**Feature Branch**: `004-audio-replay`
**Created**: 2026-12-22
**Status**: Done, released in 0.1.0 (Milestone 4 of the engineering plan reviewed with the project's mentor). SC-002 and SC-003 met; SC-001 not met as written (its outcome below), then met with another fix (2026-12-31, below); re-checked 2026-12-24 (T008-T014)
**Input**: a mishearing becomes a test. On the 18 December call (20261218-154424) the restaurant said "chicken karahi
for 1450" and the agent heard "Could I For 14, 15?". Transcript replay cannot show this: it starts from the words that
were heard.

## User Scenarios & Testing

### User Story 1 - Turn a mishearing into a test (Priority: P1)

1. **Given** a stored call with the caller's audio, **When** a person drafts an audio test from one caller line, **Then**
   the test holds that stretch of the caller's audio, what the caller really said, and what must be heard.
2. **Given** a call whose record has no audio but whose audio exists as a file, **Then** the person can name the file
   and where it starts in the call.
3. **Given** a drafted audio test, **When** it is verified, **Then** it must fail on what was heard on the original call;
   a test that passes there is refused, as for transcript tests.
4. **Given** a drafted audio test, **Then** it cannot be approved until the person says they listened to the clip.

### User Story 2 - Run audio tests (Priority: P1)

1. **Given** an approved audio test, **When** tests run, **Then** the clip is played into the agent's own recogniser,
   with the agent's settings, and what it heard is judged.
2. Transcript and audio results are reported apart, each with its own counts.
3. A recogniser that is down, refuses, or times out is reported as "could not run", not as a failed test.
4. Changing the clip after approval cancels the approval.

### Edge Cases

- The clip is missing, or its contents no longer match the test.
- A clip boundary falls outside the call's audio.
- The recogniser hears nothing at all.
- Numbers written as digits, with commas, or as words ("fourteen fifty").
- Audio tests and transcript tests in the same folder and the same run.

## Requirements

- **FR-001**: Audio tests judge only what was heard: words (a pattern) and numbers. They never judge what the agent did.
- **FR-002**: A new kind of test and new checks keep test schema version 1 (ADR-07); an older release refuses them by
  name.
- **FR-003**: The core knows no framework: playing audio into a recogniser lives in the LiveKit adapter.
- **FR-004**: Audio is written only next to the user's tests; nothing goes into the harness's own repository. The
  harness says so when it writes a clip.
- **FR-005**: Unit tests use no network and no real recogniser.

## Success Criteria

- **SC-001**: Using the 18 December clip, the test fails on that call's recogniser settings (order-agent as it was
  before the common dish words became key terms, 67bc25c, added 18 minutes after the call) and passes on the current
  ones, counted over repeated runs. If the clip does not separate the two, another mishearing is chosen.
  **Outcome (2026-12-22):** the planned clip no longer reproduces. Two other mishearings from the same call reproduce
  10/10 with the call's settings, but today's Deepgram settings do not fix them either; they separate Deepgram (0/10)
  from order-agent's local Whisper (10/10). So the harness tells two recognisers apart on real audio, and it found a
  mishearing still open on the current agent. The criterion as written (call-time settings vs current) is not met:
  there is no current fix to pass. See research.md.
  **Outcome (2026-12-31, 0.25.0):** met with another fix. On the call's settings both tests fail 10/10, hearing what
  the call heard. With the gateway's recogniser changed (AssemblyAI `u3-rt-pro` or Speechmatics `enhanced`, the same
  key terms), both pass 10/10. Nothing else in the replay changed. See research.md.
- **SC-002**: A test made from a transcript and a test made from audio run together; the report shows each mode's
  results apart.
- **SC-003**: Verifying an audio test costs nothing: it uses what was heard on the call, with no recogniser.

## Assumptions

- The person drafting the test tells the harness what the caller really said; the harness does not guess it.
- The recogniser is whatever the agent's project builds for its calls; the harness asks the project for it, as it asks
  for the agent.
- The 18 December audio is order-agent's own saved caller audio (16 kHz, mono), which starts when the first audio frame
  reached the recogniser.
