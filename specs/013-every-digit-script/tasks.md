# Tasks: Phone numbers in every digit script

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests in `tests/test_redact.py` (fail first): a number in each of the 68 scripts replaced, without and
  with a country; one label with its ASCII form; amounts and times in other scripts stay; mixed scripts; superscript
  and circled digits stay; the call-id warning (FR-001 to FR-003)
- [x] T002 `store/redact.py`: `_PLAIN` maps every decimal digit; full suite, ruff, mypy
- [x] T003 Sweeps against 0.5.0: SC-001 to SC-004, speed; results in `research.md`
- [x] T004 README "Personal data"; `specs/README.md` row 13 (FR-005)
- [x] T005 Independent review; fixes test-first; sweeps again after every fix
- [ ] T006 PR, CI, merge; notes
