# Tasks: Show interruptions and timing

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests (fail first): schema fields; importer fills them, leaves bad ones out, keeps offsets of records without them (FR-001, FR-002)
- [x] T002 `schema/calls.py`, JSON schema, `adapters/folder.py`
- [x] T003 Tests (fail first): replies and cut-offs (FR-003, FR-004)
- [x] T004 `evaluation/timing.py`; `show` and the `check` line
- [x] T005 Tests (fail first): `warm_up`, `record()` calls it and survives its failure (FR-005)
- [x] T006 `adapters/livekit/recorder.py`
- [x] T007 SC-001 on the scripted call; SC-003 five calls with the warm-up; README, docs, `specs/README.md` row 25, `research.md`; suite, ruff, mypy, mutations
- [ ] T008 Independent review; fixes test-first
- [ ] T009 PR, CI, merge, release; notes
