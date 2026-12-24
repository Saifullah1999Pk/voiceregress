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

## Phase 2: Convergence (independent review)

The review broke the T013 fix on purpose and measured it against main: it cut a number read digit by digit in the
middle (a new leak, and a date after it lost). Redesigned, not patched again; each rule below has its tests.

- [x] T015 A number is cut from the next only where a whole number (10 digits) comes before the gap per US2/AC1, US2/AC3 (contradicts: review R1, R2)
- [x] T016 A number in figures ends at a full stop; a dot sits inside one only between groups, as in 0300.1234567, not in "1.5", "12.50" or a date per US2/AC3 (partial: review R6)
- [x] T017 The second of two numbers may open with a bracket or a plus, and may be in words with "double" per US2/AC1 (partial: review R3, R4)
- [x] T018 A number in figures that is whole before its last group, after a space, ends there ("0300 1234567 150 rupees"); an "00" prefix is no digit of it per US2/AC3 (partial: found by measuring)
- [x] T019 Three numbers in a row: the second is cut from the third as the first from the second per US2/AC1 (partial: found by measuring)
- [x] T020 No copy of the text per number found: long lines stay linear per plan (partial: review R7)
- [x] T021 Two rules of one kind must have names, or their findings and test files cannot be told apart; `check` shows each finding's rule per FR-002, spec edge case "two rules of one kind" (partial: review C1, C2)
- [x] T022 README and research say what was measured, and the holes that are left per FR-006 (partial: review R5)

## Phase 3: Convergence (second review)

The second review found two new leaks in the T015-T020 redesign (`+92 300 123 45 67` gave `[phone-A] 67`; `0300.
1234567` was not replaced). A third patched way of cutting was not tried.

- [x] T023 Take back T013 and T015-T020: redaction is 0.2.0's again; what they found is written in the README and as tests expected to fail (`test_a_known_hole`), and goes to a milestone of its own per US2/AC1 (contradicts: second review)
- [x] T024 Keep what holds on 0.2.0: T009-T012, T021, the tests of other countries' writings, and the guards that what follows a number stays per US2/AC1, US2/AC3
