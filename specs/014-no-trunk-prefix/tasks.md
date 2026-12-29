# Tasks: Home numbers written without their trunk prefix

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests in `tests/test_redact.py` (fail first): IN, PK, GB, NG, TR numbers without their 0, grouped and in one
  block, replaced with the country; one label with the `+` and home forms; lists in `IN` not carved; next to other
  digits and oddly grouped left; no country unchanged (FR-001 to FR-004)
- [x] T002 `store/redact.py`: the rule in `_as_its_country_writes`; full suite, ruff, mypy
- [x] T003 Sweeps against `main`: SC-001 to SC-004; results in `research.md`
- [x] T004 README "Personal data"; `specs/README.md` row 14 (FR-006)
- [x] T005 Independent review; fixes test-first; sweeps again after every fix
- [x] T006 PR, CI, merge; notes
