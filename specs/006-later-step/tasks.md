# Tasks: Replay a later step of a reply

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Schema: `already_done`, its validator, `replay_steps`; old hashes unchanged (FR-001, FR-002, SC-003)
- [x] T002 [US1] `draft` and `recorded_response` for a later step; the 224-conversation count (SC-001)
- [x] T003 [US2] Both drivers build the context from `replay_steps`
- [x] T004 [LIVE] (measured: SC-002 not met, research.md) One refused finding: import, draft, verify, approve (measurement copy), 10 runs on the agent of its time and 10 on today's (SC-002)
- [x] T005 ADR-09, README, review, findings fixed

## Phase 1: Convergence (2026-12-24)

A re-check against the spec: 37 small breaks of `already_done`, `replay_steps`, drafting and the replays (33 caught), and
an independent review against LiveKit Agents 1.9.6's source. Each task: the test first, seen failing, then the code.

- [x] T006 [US2] A tool that raised is replayed to the model as an error, as on the call (LiveKit sends `is_error`; Gemini then gets `{"error": ...}`): a new optional `raised` on recorded results and test steps, read from the recording, kept by `draft`; old hashes unchanged per US2.1, FR-001 (bug)
- [x] T007 [US2] The agent's words and the tool calls of the same step reach the model as one message (LiveKit groups them by id), not two per edge case "spoke, then called a tool" (bug)
- [x] T008 [US1] `verify` refuses a test whose `already_done` no longer lists the agent's steps before the failing one (left out, a step added, another call): the replay would judge a step that never failed; the words may still be corrected per US1.2, constitution IV (bug)
- [x] T009 [US1] Two calls with one id in `already_done`, and two results for one call in a record, are refused with a reason (a record's gave a traceback) per FR-002 (bug)
- [x] T010 [US1] Pinned: the judged step stops at a note; what the agent said in the failing step is its recorded response; a refusal is not a raise per US1.2 (unpinned)
- [x] T011 ADR-09 (signatures since Milestone 7; notes; the re-check), FR-002, the README's Pipecat line, plan.md per plan.md (doc)
