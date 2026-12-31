# Feature Specification: Speech of the agent's code outside the model's context

**Feature Branch**: `033-code-speech`
**Created**: 2026-12-31
**Status**: Draft (Milestone 33)
**Input**: The README's "not yet" list: on Pipecat, agent speech that never enters the model's context (a filler or a
greeting said with `TTSSpeakFrame(..., append_to_context=False)`) is counted as part of the next reply: the recorder
gives every agent message the speech since the one before. The reply then seems to start early (wrong reply times in
`show` and `check`), and the filler's speech is not anywhere of its own.

## Requirements

- **FR-001**: The Pipecat recorder notes each `TTSSpeakFrame` that does not go in the context; the first stretch of
  the agent's speech that begins after it is that frame's. It is written as a `code_speech` item (its text, when it
  began and ended), and no message is given it.
- **FR-002**: The importer puts these on the call (`code_speech`: text, `spoke_from_ms`, `spoke_to_ms`, optional,
  schema version 1), not among its events: the model never saw them, so a replay never gives them to it. A span off
  the call's clock is left out with a note.
- **FR-003**: `draft-audio --over-agent` counts the code's speech as the agent speaking (a mute while the agent speaks
  followed it on the call), also as its first speech.
- **FR-004**: README, schema. A stretch of speech that held both the code's words and the reply's (no pause between)
  stays the reply's: the README says so.

## Success Criteria

- **SC-001**: On a real Pipecat pipeline with a filler said outside the context before a tool's reply, the reply's
  times start after the filler's, and the filler's are on the call.
