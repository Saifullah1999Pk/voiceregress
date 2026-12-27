# Tasks: Redaction v2

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 `phonenumbers` in the core dependencies; `Redaction.region` (optional, a known region code, else refused
  when the configuration is read) (FR-001, FR-006)
- [x] T002 Runs and their written groups (figures, spoken digits, "double"/"triple"); the cut search with a validator
  (FR-002); labels as today (FR-004)
- [x] T003 `_phones_out`: valid parts labelled, the rest through today's patterns (FR-003); no region = today
  (`+`/`00` parts only); every test that passes today still passes (SC-002)
- [x] T004 `KNOWN_HOLES` as passing tests with their region; the list of times stays replaced on purpose (SC-001)
- [x] T005 Measure on order-agent's saved texts, region PK and none: every difference from 0.2.0's output listed and
  checked by hand in `research.md`; speed (SC-003)
- [x] T006 README "Personal data"; `git diff` of schema/evaluation/regression empty (SC-004); independent review;
  fixes; PR
