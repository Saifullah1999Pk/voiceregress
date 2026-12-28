# Feature Specification: A country's number seen next to other digits

**Feature Branch**: `010-redaction-neighbours`
**Created**: 2026-12-28
**Status**: Draft (Milestone 10)
**Input**: Milestone 9 left as minor ([research](../009-redaction-v2/research.md)): "a US number written with its
leading 1 is not seen when 0.2.0 misses it" and "`has_phone` (the call-id warning) ignores the region". Measured on
2026-12-28, the first is wider. A number that only the country's numbering plan finds is replaced only when it stands
alone in its run of digits. With any digits next to it, the whole number is left in the text: "1 415 555 0132",
"table 12 415 555 0132", "415 555 0132 2 pizzas", "3 138 0000 0000" (China), "2 01 234567" (Austria). Two such
numbers back to back keep one of them. It is never worse than 0.2.0 (Milestone 9 only adds), but it leaves the very
numbers Milestone 9 set out to catch.

## User Scenarios & Testing

### User Story 1 - A country's number is replaced whatever stands next to it (Priority: P1)

A team in the United States imports a real call in which the caller says a number with digits around it.

1. **Given** a project whose country is the United States, **When** a call holding "call me at 1 415 555 0132" is
   imported, **Then** it is stored as "call me at [phone-A]": the leading 1 is the country's code, part of the number.
2. **Given** the same project, **When** "table 12 415 555 0132" or "415 555 0132 2 pizzas" is imported, **Then** the
   number is replaced and the 12 and the 2 are kept: "table 12 [phone-A]", "[phone-A] 2 pizzas".
3. **Given** the same project, **When** "415 555 0132 415 555 0199" is imported, **Then** it is stored as
   "[phone-A] [phone-B]": no digit of either number is left.
4. **Given** a project in China or in Austria, **When** "3 138 0000 0000" or "2 01 234567" is imported, **Then** the
   number is replaced and the digit before it is kept.

### User Story 2 - The call-id warning sees what import replaces (Priority: P2)

1. **Given** a project in the United States, **When** a call whose id holds "415 555 0132" is imported, **Then**
   import warns that the call id looks like it holds a phone number, as it does today for a number 0.2.0 finds.

### User Story 3 - Nothing replaced today is given back (Priority: P1)

1. **Given** any project, with or without a country, **When** any call is imported, **Then** every digit replaced by
   Milestone 9 is still replaced, and a project that names no country gets 0.2.0's output plus numbers written with a
   country code, as in Milestone 9.

### Edge Cases

- A country's number written with its country code but no "+" ("92 300 1234567" in Pakistan, "1 415 555 0132").
- A list of amounts that happens to read as a valid number of the country: replaced (a doubt is replaced), measured.
- A number with a comma inside it ("415, 555, 0132"): a list, not a number written as its country writes it; left to
  0.2.0's patterns, as today.
- A number next to a number 0.2.0's patterns found, in the same run.
- Spoken digits next to figures ("2 four one five five five five zero one three two").
- A long run (more than 64 groups): left to 0.2.0's patterns, as today.

## Requirements

- **FR-001**: With a country set, a valid number of that country in a run of digits that 0.2.0's patterns did not
  take is replaced when it is written as its country writes it (the figures of its national format, trunk prefix
  included), or with its country code in front, with or without "+" or "00", whatever digits stand before or after it
  in the run. The digits around it are kept.
- **FR-002**: Inside a run 0.2.0's patterns touched, a valid number they missed entirely is also replaced, by the
  same test as FR-001; what they took stays taken (Milestone 9's FR-003).
- **FR-003**: Each such number gets its own label where the stretch is exactly valid numbers, as in Milestone 9.
- **FR-004**: The call-id warning on import uses the configuration's country: it warns exactly when import's
  redaction would replace a phone number in the id. The recorders, which have no configuration, are unchanged.
- **FR-005**: Privacy first: nothing replaced by Milestone 9 is given back (add-only).
- **FR-006**: No change to the call record's schema, the store's format, evaluation or regression. Offline and free.

## Success Criteria

- **SC-001**: Every case in the user stories passes as a test with its country, and every Milestone 9 test passes
  unchanged.
- **SC-002**: On order-agent's saved texts (15,642 in Milestone 9), with the country set to Pakistan and with none, no
  digit replaced by Milestone 9 is left; every difference is listed and checked in `research.md`.
- **SC-003**: In random sweeps (each country's numbers among amounts, times, dates and words), a number of the
  project's country written as FR-001 says is never left in the text; newly labelled digits that are no phone number
  are counted in `research.md`.
- **SC-004**: With no country set, the output on every sweep text differs from Milestone 9's only where a number
  written with "+" or "00" is now replaced.

## Assumptions

- A number next to other digits in a transcript is usually a quantity or a table number next to a phone number, not
  one long number; that is why the digits around it are kept and not absorbed.
- One number getting two labels (the third Milestone 9 minor) was not reproduced: 9,500 valid numbers of 12 countries,
  each in its national format, got one label each. It stays a noted minor.
- Names, addresses and the audio stay out of scope.
