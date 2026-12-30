# Feature Specification: Speaking times on Pipecat

**Feature Branch**: `027-pipecat-timing`
**Created**: 2026-12-30
**Status**: Draft (Milestone 27)
**Input**: The README's "not yet": Pipecat records have no speaking times, so `show` and `check` give a Pipecat call
no reply times or cut-offs (Milestone 25 reads them from LiveKit's session report only).

## User Scenarios & Testing

### User Story 1 - A Pipecat call shown with its timing (Priority: P1)

A developer records a Pipecat call with the recorder, imports it and runs `show`: each turn says when it was spoken,
each reply how long it took, and a cut-off agent turn how far into it the caller began, as for LiveKit.

1. **Given** a Pipecat call recorded by this release, **When** it is imported, **Then** its turns carry speaking times,
   and the agent's turns the caller cut into are marked cut off.
2. **Given** an older Pipecat recording, **Then** nothing changes.

## Requirements

- **FR-001**: The Pipecat recorder notes when the caller's turns begin and end (Pipecat's user speaking frames), when
  the agent's speech begins and ends (its bot speaking frames, which come upstream), and when the caller cut in (an
  interruption frame).
- **FR-002**: Each caller or agent message written gets the speech of its speaker that began before it, as LiveKit's
  message metrics (`started_speaking_at`, `stopped_speaking_at`): the first start, the last stop; a turn still under
  way, its start only. An agent message is marked interrupted when the caller cut in while it spoke. Two messages of
  one speaker in one write: neither gets times (which speech was whose is not known).
- **FR-003**: The importer is unchanged: it reads the same metrics as for LiveKit. Older recordings import as before.
- **FR-004**: The README says Pipecat records have times; barge-in replay stays LiveKit only.

## Success Criteria

- **SC-001**: Unit tests on a fake clock: turns, replies, cut-offs, a turn still under way, two replies at once, an
  interruption while the agent is silent.
- **SC-002**: A real Pipecat pipeline whose output pushes the bot's speaking frames upstream: the record has both
  speakers' times.
- **SC-003**: Every earlier test passes unchanged.
