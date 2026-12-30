# Tasks: Follow a mishearing into the agent's decision

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests (fail first): the schema's rules for the mode (FR-001, FR-007)
- [x] T002 `schema/cases.py`, `contracts.py`, the JSON schema
- [x] T003 Tests (fail first): judging, the chain driver, one at a time, approval (FR-002, FR-003, FR-006)
- [x] T004 `evaluation/checks.py`, `regression/chain.py`, `run.py`, `approval.py`
- [x] T005 Tests (fail first): `draft-audio --then`, `verify`, `run` reporting apart (FR-004, FR-005)
- [x] T006 `regression/draft.py`, `cli/main.py`; the real drivers offline (SC-003)
- [x] T007 README, ADR-11 (FR-008); `specs/README.md` row 24; `research.md`; full suite, ruff, mypy, mutations
- [ ] T008 Independent review; fixes test-first
- [ ] T009 PR, CI, merge, release; notes
