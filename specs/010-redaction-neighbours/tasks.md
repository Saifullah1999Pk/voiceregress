# Tasks: A country's number seen next to other digits

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Tests for User Story 1 (US leading 1, digits before and after, two US numbers back to back, CN, AT) and
  "92 300 1234567" in PK; see them fail (FR-001, FR-002, FR-003, SC-001)
- [x] T002 `_as_its_country_writes` accepts country code + national number; `_run_parts` keeps parts written as
  their country writes them in any run, commas excluded; all Milestone 9 tests unchanged (FR-001, FR-002, FR-005)
- [x] T003 `has_phone(text, region)` and the import warning; test in `test_cli.py` (FR-004, User Story 2)
- [x] T004 Measure: order-agent's saved texts (PK, none) against Milestone 9's output; sweeps (PK, US, CN, AT, DE)
  for leaks and newly labelled digits; no-region differences only `+`/`00`; speed; all in `research.md`
  (SC-002, SC-003, SC-004)
- [ ] T005 README "Personal data"; `git diff` of schema/evaluation/regression empty; independent review; fixes; PR
