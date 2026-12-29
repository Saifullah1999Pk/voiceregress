# Tasks: A time or a date after a phone number stays

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests (fail first): the time and date holes move from the expected failures to closed holes, with and
  without a country; "9:30 pm"; a time joined with no space still taken; the amount hole stays (FR-001, FR-002)
- [x] T002 `store/redact.py`: `_cut_before_time` in `_stretches`; full suite, ruff, mypy
- [x] T003 Sweeps against 0.9.0 (SC-002, SC-003); README; `specs/README.md` row 19; `research.md`
- [ ] T004 Independent review; fixes test-first; sweeps again
- [ ] T005 PR, CI, merge; notes
