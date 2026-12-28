# Tasks: One number, one label

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests in `tests/test_redact.py` (fail first): one number in five writings gets one label with the country
  (FR, DE landline, SE, CH, HU); a different number after it gets the next letter; a whole call keeps the label from
  the caller's line to the agent's and to tool arguments; without a country the home and `+` forms stay two labels
  and "(0)" stays joined; pairs 0.4.0 joined stay joined; a number that is not valid is keyed as written (FR-001,
  FR-002, FR-003)
- [x] T002 `store/redact.py`: `_number`, `_keys`, `_Labels._label` with keys looked up in order and letters counted
  per label; full suite, ruff, mypy (FR-001 to FR-003)
- [x] T003 Sweeps against 0.4.0 (`scratchpad/m12_measure.py`): SC-001 to SC-004, speed; results in `research.md`
- [x] T004 README "Personal data"; `specs/README.md` row 12 (FR-005)
- [ ] T005 Independent review (the plan's review focus); fixes test-first; sweeps again after every fix
- [ ] T006 PR, CI, merge; notes
