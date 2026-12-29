# Tasks: Digits inside a hexadecimal id are no phone number

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests (fail first): a hex id kept in a text and in the call id; phone numbers after other letters and
  short hex words still replaced (FR-001, FR-002)
- [x] T002 `store/redact.py`: `_in_hex_id` in `_stretches`; full suite, ruff, mypy
- [x] T003 Sweeps against 0.10.0 (SC-002, SC-003); README; `specs/README.md` row 20; `research.md`
- [x] T004 Independent review (three rounds); fixes test-first; sweeps again
- [x] T005 PR, CI, merge; notes
