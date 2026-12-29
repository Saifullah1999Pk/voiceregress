# Feature Specification: A time or a date after a phone number stays

**Feature Branch**: `019-time-after-number`
**Created**: 2026-12-29
**Status**: Draft (Milestone 19)
**Input**: A hole kept since Milestone 2, as a strict expected failure in the tests and in the README ("a short
number, time or date right after a phone number can go with it"). 0.2.0's pattern for a number starting with 0 reads up
to 14 more digits, so it takes the hour of a time or the year of a date that follows: "0300 0000001 22:00" becomes
"[phone-A]:00", "0300-0000001. 2026-12-18" becomes "[phone-A]-12-18", "0300 1234567 9:30 pm" becomes
"[phone-A]:30 pm". A test whose rule checks a time the agent said (a delivery time, an appointment) then fails, or
reads a broken time. Milestone 9 promised that what 0.2.0 replaced stays replaced; this milestone makes one narrow,
stated exception.

## User Scenarios & Testing

### User Story 1 - The time stays (Priority: P1)

1. **Given** "0300 0000001 22:00" (with or without a country), **When** it is imported, **Then** it is "[phone-A]
   22:00".
2. **Given** "0300-0000001. 2026-12-18", **Then** "[phone-A]. 2026-12-18"; **given** "0300 1234567 9:30 pm",
   **then** "[phone-A] 9:30 pm".

### User Story 2 - No digit of a number comes back (Priority: P1)

1. **Given** any text, **When** it is redacted, **Then** the only digits given back, compared with 0.9.0, are the
   first group of a time or a date that follows a phone number.

### Edge Cases

- An amount after a number ("0300 0000001 150 rupees"): still taken; nothing in its shape tells it from the number's
  end. It stays a known hole.
- A time joined to the number with no space ("0300 0000001-22:00"): taken, as now.
- A time whose first group is the number's own end, where the digits before it are no phone number shape: taken.
- A time in any digit script: as in ASCII (Milestone 13).

## Requirements

- **FR-001**: When a replaced stretch's last group of digits is set apart from the rest by a space (or ". "), starts a
  time (`h:mm`, `hh:mm`) or an ISO date (`yyyy-mm-dd`), and the digits before it are by themselves a phone number to
  0.2.0's patterns, that group is not replaced.
- **FR-002**: Nothing else that 0.9.0 replaced is left.
- **FR-003**: No change to the schema, the test files, evaluation or regression.
- **FR-004**: The README's hole names only amounts.

## Success Criteria

- **SC-001**: The two expected failures for a time and a date pass, with and without a country.
- **SC-002**: Random texts of numbers, times, dates, amounts and words under 10 settings: every digit given back is
  the first group of a time or a date in the text; no digit of a phone number written in the text is left.
- **SC-003**: order-agent's saved texts: only texts holding a number followed by a time or a date change.
- **SC-004**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- A phone number holds no ":" and no date. A group that starts one ends the number before it, if what is before it is
  a phone number by itself.
