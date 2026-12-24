# Tasks: One real failure, end to end

Each task: write the tests, see them fail, write the code, see everything pass, commit.

## Foundations (Milestone 0)
- [x] T001 Package, ruff, strict mypy, CI, decision records
- [x] T002 `schema`: call record, test case, version rules, content hash; `schemas/*.json` exported and kept in step
- [x] T003 `schema/contracts.py` and the import-boundary test

## US1 Find the problem
- [x] T004 [US1] `store/files.py`
- [x] T005 [US1] `evaluation/numbers.py`, `evaluation/rules.py`

## US2 Turn it into an approved test
- [x] T006 [US2] `evaluation/checks.py`, `regression/draft.py`
- [x] T007 [US2] `regression/approval.py`

## US3 Run it on its own
- [x] T008 [US3] `regression/run.py` with exit codes and repeats
- [x] T009 [US3] `adapters/livekit/transcript.py`
- [x] T010 [US3] `cli`

## The real call
- [x] T011 In order-agent: exporter for its saved reports
- [x] T012 In order-agent: `order_agent.replay_target:build`
- [x] T013 Import, check, draft, verify, approve on the real call (SC-001, SC-002)
- [x] T014 Run from a clean folder, 20 runs on order-agent as it is (SC-003, SC-004)
- [x] T015 Fix order-agent, 20 runs with the same test (SC-005)
- [x] T016 Count the rule's false alarms on the saved calls (SC-006)
- [x] T017 README, independent review, findings fixed

## Phase 1: Convergence

Re-checked on 2026-12-24 against main (0.2.0): every requirement, scenario, edge case and review-focus item, for code
and for a test that pins it.

- [x] T018 Test `run` from a folder holding only the test and the configuration, no call store per US3/AC1, SC-003 (partial)
- [x] T019 Test that `import` of a bad record names the field and stores nothing per US1/AC2 (partial)
- [x] T020 Test one test whose repeats both fail and hit errors: a failure, exit 1 per spec edge case "some repeats fail" (partial)
- [x] T021 Test that the core holds no words of any agent's domain per FR-004, Constitution II (partial)
