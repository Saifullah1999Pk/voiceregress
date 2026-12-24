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

## Phase 1: Convergence (2026-12-24)

A re-check of what the re-checks of Milestones 3, 5 and 6 did not cover: 34 small breaks of notes and thought
signatures (19 caught), and an independent review that ran both frameworks' own Gemini conversions offline. Each
task: the test first, seen failing (or catching the break it names), then the code.

- [x] T007 [US2] On Pipecat, the calls of a batch are replayed one message each, each followed by its result, as Pipecat's context holds them: Pipecat's Gemini adapter signs only a model message's last part, so a batch in one message lost its recorded signature for the placeholder per FR-005 (bug)
- [x] T008 [US2] On LiveKit, the placeholder goes only to the first call of a batch with no recorded signature, as Gemini signs and Pipecat's adapter does per FR-005 (bug)
- [x] T009 [US1] Pinned: a text signature goes to one agent reply whose text it starts (spaces aside), never a caller's line, never twice, never an empty one; a tool call keeps its first signature; a signature that is not text, a message in another role, and a loose base64 are left out or refused; the stores on the session's model and inside a fallback adapter are found, written once, bytes only; Pipecat keeps only Google's signatures with a bookmark, as given per FR-005, US1.1 (unpinned)
- [x] T010 [US2] Pinned: what each framework sends Gemini for a note mid-call (a user turn in place) and for a signed batch; a note's number counts for `argument_said` only with `from_tools` per US2.1, plan "Review focus" 4, ADR-10 (unpinned)
- [x] T011 ADR-10 says what Gemini gets for a note; comments that still said a recording keeps no signature per ADR-10 (doc)
