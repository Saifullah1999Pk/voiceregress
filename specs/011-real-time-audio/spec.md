# Feature Specification: An audio test's clip plays at the speed it was spoken

**Feature Branch**: `011-real-time-audio`
**Created**: 2026-12-29
**Status**: Draft (Milestone 11)
**Input**: Milestone 4's open limit ([research](../004-audio-replay/research.md), "The 3 s between finals"). LiveKit's
gateway client (1.9.1 and 1.9.6) ends a stream 3 s after the last final transcript once the input has ended, with no
option to change it. The LiveKit driver pushes a clip as fast as it can, so the input ends at once. A recogniser that
works through the audio at the speed it was spoken then gives only its first line. Measured on 2026-12-29 through
LiveKit's gateway, with the two approved clips joined by 5 s of silence (`research.md`): AssemblyAI and Cartesia lost
the second line in 3 of 3 runs pushed fast, and gave both in 3 of 3 played in real time. Deepgram gave both either
way, even with a 30 s pause or 80 s of speech. Such a test fails for a reason that is voiceregress's, not the agent's.

## User Scenarios & Testing

### User Story 1 - Every line of a clip is heard, whatever the recogniser's speed (Priority: P1)

A team's LiveKit agent uses a recogniser that transcribes at the speed of speech (AssemblyAI, Cartesia), and an audio
test's clip holds two lines with a pause between them.

1. **Given** that test, **When** it runs, **Then** the recogniser is given the clip at the speed it was spoken, and
   what it heard holds both lines, as on the call.
2. **Given** a recogniser that answers faster than real time (Deepgram), **When** the same test runs, **Then** it
   hears the same words as before.

### User Story 2 - The time limit is for the answer, not for the clip (Priority: P1)

1. **Given** a clip longer than the time limit (`timeout`, 30 s by default), **When** its test runs, **Then** it is
   not "could not run" just because the clip took that long to play: the limit counts from the end of the clip.

### Edge Cases

- A recogniser that does not stream (it is given the whole clip at once): unchanged.
- The half second of silence after the clip: played in real time too.
- A recogniser that fails or closes while the clip is playing: "could not run", at once, not after the clip.
- A run stopped by the time limit while the clip plays: the stream is closed, as today.
- Pipecat's audio driver: unchanged. Pipecat has no such limit, and its segmented recognisers wait for their whole
  transcription (Milestone 8).

## Requirements

- **FR-001**: On LiveKit, a streaming recogniser is given the clip one 20 ms frame at a time, each when its time
  comes from the start of the clip, as on a call.
- **FR-002**: The time limit is counted from the end of the clip (its playing time is added to it).
- **FR-003**: A recogniser that does not stream, and the Pipecat driver, are unchanged.
- **FR-004**: No change to the schema, the test files, their hashes, evaluation or regression.
- **FR-005**: The README says that an audio test takes as long as its clip, and why.

## Success Criteria

- **SC-001**: A stand-in for LiveKit's gateway client with a recogniser working at the speed of speech gives both
  lines of a two-line clip with the change and only the first without it (a unit test, no network).
- **SC-002**: Through LiveKit's gateway, the joined clip gives both lines with AssemblyAI and with Cartesia in 3 of 3
  runs each, through voiceregress's own driver.
- **SC-003**: Saif's two approved audio tests give the words they gave before (Deepgram "pickup", "thigh"), 3 of 3
  each.
- **SC-004**: `git diff` of schema, store, evaluation and regression over this milestone is empty.

## Assumptions

- Playing a clip in real time is how the agent heard it on the call, so it is also the faithful replay. Its cost is
  time: a run takes as long as its clip, plus the recogniser's answer.
- A faster mode for recognisers known to answer faster than real time is not offered: no one has asked for it, and it
  would bring the limit back.
