# Feature Specification: Home numbers written without their trunk prefix

**Feature Branch**: `014-no-trunk-prefix`
**Created**: 2026-12-29
**Status**: Draft (Milestone 14)
**Input**: Found while testing Milestone 13. With the project's country named, a number written as its country writes
it at home is replaced only with its trunk prefix (the leading 0 in most countries): "098765 43210" in India,
"0300 1234567" in Pakistan. Milestone 10 chose this so that a list of amounts in a country whose numbers start with 0
is not taken for one. But many people write their number without the 0. In India a mobile number is nearly always
written "98765 43210" or "9876543210", and in Pakistan "3001234567" is common. Measured on 2026-12-29 (`research.md`):
the example numbers of the 111 countries whose home writing has a trunk prefix, written without it, grouped as their
country groups them or in one block, with the country named: 423 of 428 were left. order-agent's saved texts hold one
such case: an agent saying "We'll call you back at 3000000###" kept the number.

## User Scenarios & Testing

### User Story 1 - A number written without its 0 is replaced (Priority: P1)

A team in India names its country (`region: IN`). The caller says "my number is 98765 43210".

1. **Given** that call, **When** it is imported, **Then** the number is `[phone-A]`.
2. **Given** "9876543210", or "+91 98765 43210" later in the call, **When** it is imported, **Then** it is the same
   `[phone-A]`.
3. **Given** a team in Pakistan and "3001234567", **When** it is imported, **Then** it is replaced too.

### User Story 2 - Lists stay lists (Priority: P1)

1. **Given** a list of amounts ("Totals 39714 61161 89684 51993"), **When** it is imported with `IN`, **Then** no
   number is carved out of it.
2. **Given** no country, **When** a call is imported, **Then** nothing changes.

### Edge Cases

- A number without its 0 next to other digits ("98765 43210 2 pizzas"): left, as now. Carving it out of a run of
  digits would take numbers out of lists of amounts.
- Grouped as its country does not group it ("987 654 3210" in India): left, as now.
- A ten-digit id or two amounts that are, digit for digit, a valid number of the country written without its 0 ("order
  9876543210", "91031 24618" in India): replaced. A doubt is replaced, as for every other number.
- Countries whose home writing has no trunk prefix (the US, China's mobiles): unchanged.

## Requirements

- **FR-001**: With a country named, a valid number of that country written without its trunk prefix, of at least 8
  digits, is replaced when no other figures stand in its run of digits (words such as "One" after a full stop may),
  grouped as the country groups it written with its country code, or in one block from 10 digits. A decimal, a time or
  a date is not one (changed after the review).
- **FR-002**: Only ever adds: nothing replaced before is left.
- **FR-003**: Without a country, nothing changes.
- **FR-004**: It has the label of the same number written any other way (Milestone 12).
- **FR-005**: No change to the schema, the test files, evaluation or regression.
- **FR-006**: The README says which writings are now seen, and that ids and pairs of amounts shaped like such a
  number are replaced too.

## Success Criteria

- **SC-001**: The 428 writings of the measurement: every grouped writing of 8 digits or more, and every one-block
  writing of 10 digits or more, replaced (now 423 left).
- **SC-002**: Random texts mixing such numbers with amounts, ids, times and dates, under 12 settings: no digit replaced
  before is left.
- **SC-003**: order-agent's saved texts: only the number above changes (no country, PK, IN).
- **SC-004**: Random lists of amounts, ids and code groups: how often each country now replaces something is measured
  and written down in `research.md` and the README (a cost, not a target).
- **SC-005**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- Taking a number only when it is all of its run is the line between the two errors. A prototype that also carved
  numbers out of longer runs labelled 37% of random lists in India, against 20% when the number must be all of its run,
  and closed the measured hole just as fully.
