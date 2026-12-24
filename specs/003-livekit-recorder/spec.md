# Feature Specification: Recording from LiveKit

**Feature Branch**: `003-livekit-recorder`
**Created**: 2026-12-22
**Status**: Done, released in 0.1.0; the live proof (T005) measured on 2026-12-23 (Milestone 3 of the engineering plan reviewed with the project's mentor). SC-001 to SC-004 met (research.md); re-checked 2026-12-24 (T007-T015)
**Input**: new failures must arrive complete, so they can be replayed. The first planned failure (17 December) could
not be replayed because order-agent's own report left out tool calls the caller had cut off.

## What LiveKit already gives

LiveKit Agents 1.9 keeps the whole conversation the model saw, with every tool call and result (also the cut-off and
interrupted ones), in `session.history`, and builds a session report from it at the end of a job. It saves that report
to disk only in console mode, and its own audio recording also uploads to LiveKit Cloud when the agent runs there. The
recorder uses the report and LiveKit's recorder class, and uploads nothing.

## User Scenarios & Testing

### User Story 1 - Record a call without changing it (Priority: P1)

1. **Given** an agent that calls `record(ctx, session, folder, ...)`, **When** a call ends, **Then** the folder holds
   LiveKit's session report, the call's audio (caller and agent as separate channels), and what the agent was
   started with.
2. **Given** the recorder fails at any point, **Then** the call goes on unaffected, and what was written says what
   went wrong.
3. **Given** the process stops before the call ends, **Then** what was said and done up to then is on disk.

### User Story 2 - Import a recorded call (Priority: P1)

1. **Given** a recording folder, **When** it is imported, **Then** it becomes a call record with no agent-specific
   exporter: turns, tool calls, results, times, audio, agent inputs and version.
2. Lines that were cut off are marked as such.
3. **Given** a recording without its report, **Then** it is imported from what was written during the call, and the
   record says that the report is missing.

### User Story 3 - Know what can be replayed (Priority: P2)

1. **Given** a stored call, **Then** `import` and `check` say which replay modes it allows, and why not the others.
2. The 17 December call is listed as transcript only, with "no caller audio" as the reason.

### Edge Cases

- A call with no caller line at all, or no audio frame at all.
- A recording folder written by an older or newer recorder.
- Two calls in one room name: each recording gets its own folder.
- Tool arguments that were not valid JSON.

## Requirements

- **FR-001**: `voiceregress.adapters.livekit.record` MUST never raise into the agent; errors are written down.
- **FR-002**: Nothing is sent anywhere: files are written only to the folder given.
- **FR-003**: Optional fields added to the call record keep schema version 1 (ADR-01).
- **FR-004**: The importer MUST NOT need the agent's own code.

## Success Criteria

- **SC-001**: A live order-agent call is recorded and imported with no order-agent exporter.
- **SC-002**: Forcing a recorder error during a call leaves the call unaffected and marks the record incomplete.
- **SC-003**: The 17 December call is listed as transcript only, with "no caller audio" as the reason.
- **SC-004**: A recorded call with a cut-off tool call keeps it, so a replay sees what the model saw.
