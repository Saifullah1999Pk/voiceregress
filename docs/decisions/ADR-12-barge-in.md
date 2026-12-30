# ADR-12: Barge-in tests

**Status**: accepted, 2026-12-30. Adds to ADR-08 and ADR-11.

## Decision

A fourth mode, `barge_in`, still schema version 1. Its test holds a clip, the one caller line in it (what the caller
really said), `agent_speech` (when the agent spoke on the call, from the start of the clip) and only the checks
`heard` and `heard_number`. A run builds the project's session (`session:`, a LiveKit `AgentSession`), plays the clip
into it at the speed of speech while the agent speaks silence for each span, with an agent of voiceregress's that
never answers and never reaches the model, and judges the session's final transcripts. `verify` judges the line as
heard on the call; `approve` needs `--listened`. LiveKit only for now.

## Why

An audio test plays a clip into the recogniser with no agent speaking, so words a session loses while the agent
speaks pass it (Milestone 25: 6 of 6 calls lost them, the recogniser alone heard them). Replaying through the
session, with the agent speaking when it spoke, is what loses them again (research). A mode of its own, not a field
on an audio test: it needs another target and runs another path, and an older release refuses the mode (ADR-07).
The agent's words are left out: the session reacts to its speaking, and its model would answer differently each time.
