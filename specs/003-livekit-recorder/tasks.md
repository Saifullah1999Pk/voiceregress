# Tasks: Recording from LiveKit

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Optional fields `interrupted`, `track`; `replay_modes`; modes shown by `import` and `check` (SC-003)
- [x] T002 [US2] `RecordingSource`: from a recording folder to a call record, report or events only (SC-004)
- [x] T003 [US1] `record()`: events as they happen, report and audio at the end, errors written down (SC-002)
- [x] T004 In order-agent: record live calls to a folder when configured
- [x] T005 A live call recorded and imported (SC-001); a forced recorder error (SC-002): scripted, 2026-12-23
- [x] T006 README, review, findings fixed (see research.md)

## Phase 1: Convergence (2026-12-24)

A re-check against the spec: 76 small breaks of the code (mutation testing) and an independent review read against
LiveKit Agents 1.9.6's source. Each task: the test first, seen failing (or, for behaviour already right, seen catching
the break it names), then the code.

- [ ] T007 [US1] One item that cannot be written stops neither the other items nor the recording of the rest of the call: the history, the handlers and each item have their own `try` per FR-001 (bug)
- [ ] T008 [US1] Items LiveKit puts in the history with no event (a tool's late result `<id>_final`, after an interruption or `ctx.update()`; instruction changes) are written during the call, so a call that stops early keeps them per US1.3, SC-004 (bug)
- [ ] T009 [US1] Agent inputs that are not plain JSON (a time, a path) are written as text instead of leaving the call unrecorded per FR-001 (bug)
- [ ] T010 [US2] A line of `events.jsonl` that cannot be read, a tool result with no call, a change of the agent's instructions or tools after the first line, and audio that was started but is missing or empty are each listed in `gaps` instead of dropped in silence per US2.3, FR-004 (bug)
- [ ] T011 [US1] Pinned: a room name with path characters gives a folder inside the one given, whose name is a valid call id; two calls in one second get two folders per FR-002, Edge Cases (unpinned)
- [ ] T012 [US1] Pinned: `recording.json` is replaced whole (a failed write leaves the previous one); `events.jsonl` is flushed per item; `finished`, errors and the audio's start are written; errors are cut to 300 characters per US1.2, US1.3, plan "Review focus" 1 and 4 (unpinned)
- [ ] T013 [US1] Pinned: an error while closing the audio, putting it back, attaching to the session or registering the end of the call never reaches the call per FR-001 (unpinned)
- [ ] T014 [US2] Pinned: without a report the call ends at its last item; with one, at the report's time; items written out of order are put in order; a line that was not cut off carries no `interrupted` (so hashes do not change); only the caller's and the agent's messages are turns; `{"success": false}` is a failed tool; arguments that are JSON but not an object are invalid; audio with no start time is not referenced per US2.1, US2.2, FR-003, plan "Review focus" 2 and 3 (unpinned)
- [ ] T015 The LiveKit recorder uses the shared folder writer (one copy of whole-file writing, folder names and the error cap); docstrings and plan.md say what the code does per plan.md "Files and interfaces" (doc)
