# Tasks: One real failure, end to end

Each task: write the tests, see them fail, write the code, see everything pass, commit.

## Foundations (Milestone 0)
- [ ] T001 Package, ruff, strict mypy, CI, decision records
- [ ] T002 `schema`: call record, test case, version rules, content hash; `schemas/*.json` exported and kept in step
- [ ] T003 `schema/contracts.py` and the import-boundary test

## US1 Find the problem
- [ ] T004 [US1] `store/files.py`
- [ ] T005 [US1] `evaluation/numbers.py`, `evaluation/rules.py`

## US2 Turn it into an approved test
- [ ] T006 [US2] `evaluation/checks.py`, `regression/draft.py`
- [ ] T007 [US2] `regression/approval.py`

## US3 Run it on its own
- [ ] T008 [US3] `regression/run.py` with exit codes and repeats
- [ ] T009 [US3] `adapters/livekit/transcript.py`
- [ ] T010 [US3] `cli`

## The real call
- [ ] T011 In order-agent: exporter for its saved reports
- [ ] T012 In order-agent: `order_agent.replay_target:build`
- [ ] T013 Import, check, draft, verify, approve on the real call (SC-001, SC-002)
- [ ] T014 Run from a clean folder, 20 runs on order-agent as it is (SC-003, SC-004)
- [ ] T015 Fix order-agent, 20 runs with the same test (SC-005)
- [ ] T016 Count the rule's false alarms on the saved calls (SC-006)
- [ ] T017 README, independent review, findings fixed
