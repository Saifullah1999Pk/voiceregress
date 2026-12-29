# Feature Specification: Digits inside a hexadecimal id are no phone number

**Feature Branch**: `020-hex-ids`
**Created**: 2026-12-29
**Status**: Draft (Milestone 20)
**Input**: Found by testing 0.10.0 end to end on ai-receptionist (2026-12-29). 0.2.0's pattern for a number starting
with 0 does not look at the character before it, so inside a hexadecimal id it finds "a number": the call id
`call-729e9f94-099b-4703-8ca7-7bc37f49b098-20261223-174135` gives "the call id looks like it holds a phone number",
and the same happens in 13 of ai-receptionist's 14,530 saved texts with a digit (UUIDs and other hex ids in reports).
Part of such an id is then replaced in a stored call, so a replay sends a broken id. Every version since 0.2.0 does it.

## User Scenarios & Testing

### User Story 1 - An id stays whole (Priority: P1)

1. **Given** a call whose tool result holds `7bc37f49b098-20261223-174135`, **When** it is imported, **Then** the id
   is kept as it was.
2. **Given** that call's id, **When** it is imported, **Then** no warning says it holds a phone number.

### User Story 2 - Phone numbers are replaced as before (Priority: P1)

1. **Given** a phone number in a line ("call 0300 1234567", "tel:03001234567", "No. 03001234567"), **When** it is
   imported, **Then** it is replaced as before.

## Requirements

- **FR-001**: Digits of a match of 0.2.0's patterns that lie inside a UUID (8-4-4-4-12 hexadecimal digits, standing
  alone, a letter in the last group) are not replaced. What the match takes outside the UUID stays replaced, but a
  call id's date stamp ("-yyyymmdd-hhmmss") that is no valid number of the region (changed after three reviews:
  looser rules let phone numbers go).
- **FR-002**: Nothing else 0.10.0 replaced is left.
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README says that digits inside a long hexadecimal id are kept.

## Success Criteria

- **SC-001**: The call id above gives no warning, and the id in a text stays whole.
- **SC-002**: Random texts of numbers, words, amounts and hex ids under 10 settings, and the review's sweeps of numbers
  joined to ids by every separator: every digit given back, compared with 0.10.0, lies inside a UUID or is a date
  right after one; no phone number written in the text is left.
- **SC-003**: order-agent's saved texts: unchanged (their ids are 32 digits with no dashes, which stay as 0.10.0 left
  them).
- **SC-004**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- A phone number is not written glued to a hexadecimal id of 16 or more characters. The region's own reading
  (Milestone 9 onward) already refuses digits joined to a word.
