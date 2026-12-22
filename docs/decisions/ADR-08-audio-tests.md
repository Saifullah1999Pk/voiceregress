# ADR-08: Audio tests

**Status**: accepted, 2026-12-22. Adds to ADR-01 and ADR-07.

## Decision

An audio test is a test case in mode `audio`, still schema version 1. It holds a clip of the caller's audio (a WAV
file next to the test, with its SHA-256 and its place in the call), what the caller really said, and only the checks
`heard` and `heard_number`. A transcript test takes no clip and none of those checks.

`verify` judges the line as it was heard on the call. `approve` needs `--listened`, and records it: a person says what
was said, and only a person who heard the clip can.

## Why

A mishearing cannot be judged from the agent's next step: by then the wrong words are its input. Keeping the two
modes' checks apart means an audio result never stands in for a decision, nor the other way round. The clip is in the
hash, so a changed clip cancels the approval. An older release refuses `heard` by name (ADR-07).
