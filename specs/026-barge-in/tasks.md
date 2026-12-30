# Tasks: Replay a barge-in

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests (fail first): schema (mode, `agent_speech`), judge, verify, approve, one at a time (FR-001, FR-005)
- [x] T002 schema, JSON schema, checks, approval, run
- [x] T003 Tests (fail first): `draft-audio --over-agent`, the window and spans, refusals (FR-004)
- [x] T004 `regression/draft.py`; CLI `--over-agent`, `session:`, `MODES`, the driver
- [x] T005 Tests (fail first): `SessionDriver` with LiveKit's session and a fake recogniser (SC-003, FR-002, FR-003)
- [x] T006 `adapters/livekit/session.py`
- [x] T007 SC-001/SC-002 live on the scripted call; README, ADR-12, `specs/README.md` row 26, `research.md`; suite, ruff, mypy, mutations
- [x] T008 Independent review; fixes test-first
- [ ] T009 PR, CI, merge, release; notes
