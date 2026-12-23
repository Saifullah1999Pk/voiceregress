# Tasks: Messages the agent's own code adds

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Schema: `NoteEvent`, `Note`, `already_done` ending with a note; old hashes unchanged; refused by name (SC-003)
- [x] T002 [US1] Reader and LiveKit recorder write notes; redaction; `check` shows them (SC-001)
- [x] T003 [US2] `draft` and `recorded_response` around a note; both drivers send notes
- [x] T003b Thought signatures: schema field on agent lines and tool calls; both recorders write them; the reader
  attaches them; both drivers send them back (FR-005)
- [x] T004 [US3] [LIVE] The clinic's note and its failure: record, import, check, draft, verify, approve (scratch), 10 unfixed and 10 fixed (SC-002)
- [x] T006 [LIVE] The same proof on LiveKit: clinic_livekit, call_livekit (research.md)
- [x] T005 ADR-10, README, review, findings fixed
