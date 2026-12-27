# Feature Specification: Redaction v2, phone numbers cut where they end

**Feature Branch**: `009-redaction-v2`
**Created**: 2026-12-27
**Status**: Draft (Milestone 9)
**Input**: Milestone 2's known holes in phone-number redaction (README "It is a net with holes", `KNOWN_HOLES` in
`tests/test_redact.py`, [research](../002-trusted-core/research.md)). Patterns alone cannot tell where one number ends
and the next begins: three ways of cutting were built in Milestone 2, and each opened another hole. Its research found
the likelier fix: check a cut against the numbering plan of the project's country.

## User Scenarios & Testing

### User Story 1 - Two numbers, or a number and an amount, each kept apart (Priority: P1)

A team imports a real call in which the caller says two phone numbers in a row, or a number followed by a price, a
time or a date.

1. **Given** a project whose configuration names its country, **When** a call holding "0300 1234567 0301 7654321" is
   imported, **Then** it is stored as "[phone-A] [phone-B]": no digit of either number is left.
2. **Given** the same project, **When** a call holding "0300 0000001 150 rupees", "0300 0000001 22:00" or
   "0300-0000001. 2026-12-18" is imported, **Then** the number is replaced, and the amount, time or date after it is
   stored as 0.2.0 stored it. *Revised after the reviews (2026-12-28):* 0.2.0 takes it with the number, and giving it
   back is what opened every leak the reviews found; these stay expected failures (replaced too much, never too
   little).
3. **Given** two numbers read out digit by digit back to back, **When** imported, **Then** both are replaced, apart.

### User Story 2 - A country's own way of writing a number is seen (Priority: P1)

1. **Given** a project whose country is the United States, **When** "Call 415 555 0132." is imported, **Then** it is
   stored as "Call [phone-A]." The same for a Chinese mobile number ("138 0000 0000") in a project in China.
2. **Given** a project in Pakistan, **When** "The slots are 09 00 10 00 11 00." is imported, **Then** it is still
   replaced, as today (decided 2026-12-27): a run that is no valid number of the country is also how a foreign number
   written without its country code looks ("020 7946 0958" in a project in Pakistan), and a doubt is replaced.

### User Story 3 - A project that names no country is no worse off (Priority: P1)

1. **Given** a project that names no country, **When** any call is imported, **Then** every phone number replaced
   today is still replaced, and numbers written with a country code are cut where they end.

### Edge Cases

- A run of digits that is a valid number when cut one way and two valid numbers when cut another.
- A number of another country, written with its country code, in a project with a country set.
- A run of digits that is no valid number however it is cut: kept replaced (a doubt is replaced), as today.
- A number written with a recogniser's full stop at a pause ("0300. 1234567").
- Non-Latin digits and dashes, which today's redaction already reads.
- A country name the configuration does not know: refused when the configuration is read, not on import.

## Requirements

- **FR-001**: The configuration's `redact` section takes an optional country (a two-letter region code). Without one,
  every phone number replaced today is still replaced.
- **FR-002**: With a country set, valid phone numbers of that country (or, with a country code, of any country) in a
  run of digits are replaced besides what today's patterns replace, each with its own label where the stretch is
  exactly such numbers; text the patterns did not take (amounts, times, dates, words) is kept. *Revised after the
  reviews:* what the patterns took stays taken (FR-003).
- **FR-003**: Privacy first (revised after two reviews, 2026-12-27): the numbering plan only ever adds to what
  today's patterns replace, and gives nothing back. Within their match a valid number starts where the match starts or
  another number ends, and runs on past it only by 4 or more digits (the second of two numbers, not a quantity). A
  number they miss is taken only when its whole run is one valid number written as its country writes it.
- **FR-004**: The same number keeps the same label however it was written, as today.
- **FR-005**: No change to the call record's schema, the store's format, evaluation or regression; only how text is
  cut before it is stored. Import still prints what it replaced.
- **FR-006**: Offline and free: no network when importing; the numbering data ships with the package.

## Success Criteria

- **SC-001** (revised after the reviews): the holes where a number is left in the text (two numbers in a row, numbers
  read back to back, "415 555 0132", "138 0000 0000") pass with their project's country. The holes that replace too
  much (an amount, a time or a date taken with a number, a list of times) stay, as expected failures: giving digits
  back is what opened every leak the reviews found.
- **SC-002**: Every redaction test that passes today still passes unchanged.
- **SC-003**: On order-agent's saved texts (7,929 in Milestone 2), with the country set to Pakistan and with none,
  every text in which a phone number was replaced before still has no digit of that number left; each difference from
  today's output is listed and checked by hand in `research.md`.
- **SC-004**: `git diff` of `src/voiceregress/{schema,evaluation,regression}` over this milestone is empty, and in
  `store` only the redaction changes.

## Assumptions

- Google's numbering plans (libphonenumber) are the reference for "a valid phone number of a country"; Milestone 2
  measured that they read `+92 300 123 45 67`, `0300. 1234567` and `+49 30 0000 0000 12` right, but cannot find two
  national numbers in a row by themselves. Here they check the cuts that the existing patterns propose.
- order-agent's calls are in Pakistan; its configuration will name `PK`.
- Names, addresses and the audio stay out of scope, as the README says.
