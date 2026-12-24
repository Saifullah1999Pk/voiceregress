# Tasks: A core others can trust

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 `Pattern`, `NotSaidCheck`, `says`, judging, ADR-07, exported schema
- [x] T002 [US1] `required_first`, `never_say`, `asked_again`, rule names
- [x] T003 [US2] `store/redact.py`
- [x] T004 [US2] `redact` in the configuration and on import
- [x] T005 The second failure: import, check, draft, verify (SC-001)
- [x] T006 Fix order-agent; 20 runs of both failures (SC-002, SC-003)
- [x] T007 False alarms of every rule on the saved calls (SC-004); redaction on the real calls (SC-005)
- [x] T008 README, review, findings fixed

## Phase 1: Convergence

Re-checked on 2026-12-24 against main (0.2.0): every requirement, scenario, edge case and review-focus item, for code
and for a test that pins it; then 45 small breaks of this milestone's code, one at a time. The rules, the phrases, the
patterns and the import were all caught; five breaks in redaction were not.

- [x] T009 Test that a number read out with "double" or "triple" gets the same label as its figures per US2/AC1, spec edge case "with double" (partial)
- [x] T010 Test that the 27th different number gets its own label (`[phone-AA]`), never a used one per US2/AC1 (partial)
- [x] T011 Test that a phone number joined by underscores in a call id is pointed out per plan review focus 5 (partial)
- [x] T012 Test that the tail of a longer number, a decimal or a time is not taken for a phone number per US2/AC3 (partial)
- [x] T013 Two phone numbers side by side (a space, a dash or a full stop between them) are both replaced whole: a match ran into the next number and left its tail in the store ("0300 1234567 0301 7654321" gave "[phone-A] 7654321") per US2/AC1, FR-005 (contradicts; found while writing T010)
- [x] T014 README: a price said right after a phone number with nothing between them is taken as part of it, and three numbers read digit by digit with nothing between them may not be cut where they end per US2/AC1, US2/AC3 (partial: known limits, written down)
