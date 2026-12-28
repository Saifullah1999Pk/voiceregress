# Feature Specification: One number, one label

**Feature Branch**: `012-one-label`
**Created**: 2026-12-29
**Status**: Draft (Milestone 12)
**Input**: The minor left open by Milestones 9 and 10 ([research](../010-redaction-neighbours/research.md), "Left as
minor"): the same phone number written two ways can get two labels. A label stands for the last ten digits as written,
so a number whose own digits (without the country code) are fewer than ten gets one label written with its country
code and another written as its country writes it at home. Measured on 2026-12-29 with the example numbers Google's
numbering plans give for every country (a mobile and a landline each): with the project's country named, "+33 6 12 34
56 78" and "06 12 34 56 78" are two labels, and so are 365 of 489 such pairs, in 191 countries. Pakistan, the US, the
UK and Italy are not touched: their numbers have ten digits after the country code, or keep their leading 0. A test
that checks that the agent read back the caller's number then fails, though the agent said the same number.

## User Scenarios & Testing

### User Story 1 - The same number keeps its label however it is written (Priority: P1)

A team in France names its country (`region: FR`). On a call the caller gives "+33 6 12 34 56 78", and the agent reads
it back as "06 12 34 56 78".

1. **Given** that call, **When** it is imported, **Then** both are `[phone-A]`, and a rule that the agent said the
   caller's number sees the same label.
2. **Given** the number also written "0033 6 12 34 56 78", "33 6 12 34 56 78" or "+33 (0)6 12 34 56 78", **When** it
   is imported, **Then** each is `[phone-A]`.
3. **Given** a second, different number in the same call, **When** it is imported, **Then** it is `[phone-B]`.

### User Story 2 - Nothing that shared a label before is split (Priority: P1)

1. **Given** any call that 0.4.0 imports with two places sharing a label, **When** it is imported with this version,
   **Then** they still share one label, and what is replaced is exactly what 0.4.0 replaced.
2. **Given** order-agent's saved calls (no country, PK, US), **When** they are redacted, **Then** every label is what
   0.4.0 gave.

### Edge Cases

- Without a country, a number written as its country writes it at home is read only as digits, as today: "06 12 34
  56 78" and "+33 6 12 34 56 78" stay two labels. Naming the country joins them.
- A number with a leading 0 that is part of it (Italy's "06 1234 5678"): one label with "+39 06 1234 5678", as today.
- A stretch the patterns replace as one piece (two numbers that are not both valid): one label, keyed as today.
- A number that is not valid in the numbering plan: keyed as today, by its last ten digits as written.
- Two different numbers whose last ten digits, written with their country codes, are the same: one label, as 0.4.0
  already does for numbers written with `+`. Writing a home number with its country code can now meet this.
- Labels of names and other patterns (`redact.patterns`): unchanged.

## Requirements

- **FR-001**: A phone number the numbering plan reads as valid (written with `+` or `00`, or a number of the project's
  country) gets the label of the same number written with its country code, whichever way it is written.
- **FR-002**: A place that 0.4.0 gives a label shares it with every place 0.4.0 gave the same label: labels are only
  ever joined, never split.
- **FR-003**: What is replaced does not change: only which letter a label has.
- **FR-004**: No change to the schema, the test files, evaluation or regression. Calls already stored keep their
  labels; only a new import changes.
- **FR-005**: The README says that one number keeps one label however it is written, with the project's country, and
  that a call imported again can get other letters.

## Success Criteria

- **SC-001**: With the country named, the example numbers of every country written in pairs of five ways (with `+`,
  `00`, the country code alone, at home, and with "(0)" where the country has a leading 0 to drop) get one label in at
  least 99% of the pairs both replaced (0.4.0: 48%).
- **SC-002**: Pairs of different valid numbers of one country, in every country: 0 share a label (0.4.0: 0).
- **SC-003**: Random texts mixing numbers of 14 countries in all five writings with amounts, times and words, under 15
  settings: 0 places that shared a label in 0.4.0 are split, and the replaced text is the same in every one.
- **SC-004**: order-agent's 2,222 saved files: every label is 0.4.0's (no country, PK, US).
- **SC-005**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- The key of a valid number is its last ten digits written with the country code, the key 0.4.0 already gives a number
  written with `+`. FR-002 is kept by looking up 0.4.0's key first. The cut to ten digits lets a home number meet the
  same number written with its country code but no `+`, which is read only as digits ("62 812-345-678" and
  "0812-345-678" in `ID`); a key of the whole international number would leave them two labels (the review).
- Two different numbers whose keys meet share a label, and then every writing of either does: joining is never
  undone (FR-002).
- Re-importing a call with a number written two ways gives other letters than before. Stored calls and tests are not
  re-imported by any command, so nothing stored changes.
