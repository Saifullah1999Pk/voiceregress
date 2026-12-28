# Feature Specification: Phone numbers in every digit script

**Feature Branch**: `013-every-digit-script`
**Created**: 2026-12-29
**Status**: Draft (Milestone 13)
**Input**: The side note of Milestone 12's review: no version replaces a phone number written in Devanagari digits
("०३०० १२३४५६७"). Redaction reads ASCII digits, Arabic-Indic and Extended Arabic-Indic digits (Arabic, Urdu) and
full-width digits as digits; Unicode has 68 digit scripts. Measured on 2026-12-29 (`research.md`): phone numbers that
are replaced when written in ASCII digits, written instead in each of the other 64 scripts, with no country and with 8
countries (India, Nepal, Bangladesh, Pakistan, France, the US, Thailand, Egypt): 8,064 of 30,150 texts kept digits of
the number. That is every such text in Devanagari, Bengali, Gurmukhi, Gujarati, Tamil, Telugu, Kannada, Malayalam,
Thai, N'Ko and the rest. A recogniser or a model answering in Hindi, Bengali or Thai can write its digits so, and
those numbers would then be stored and published as they were said.

## User Scenarios & Testing

### User Story 1 - A number is replaced whatever digits it is written in (Priority: P1)

A team's agent speaks Hindi; its recogniser writes the caller's number as "०३०० १२३४५६७".

1. **Given** that call, **When** it is imported, **Then** the number is `[phone-A]`, as "0300 1234567" would be.
2. **Given** the same number later written in ASCII digits, **When** it is imported, **Then** it has the same label.
3. **Given** the project's country, **When** the call is imported, **Then** numbers in any script are cut and labelled
   as they would be in ASCII digits.

### User Story 2 - Nothing else changes (Priority: P1)

1. **Given** a text in any script, **When** it is redacted, **Then** what is replaced is what would be replaced if its
   digits were ASCII, so amounts, times and dates in any script stay as they stay in ASCII ("१,७५० रुपये" stays).
2. **Given** a text without digits of the newly read scripts, **When** it is redacted, **Then** the result is 0.5.0's.

### Edge Cases

- A number whose digits mix scripts: read as the digits they are.
- Digits that are not decimal digits (superscripts "²", circled "①", Roman numerals): not digits, as today.
- Digits outside the Basic Multilingual Plane (Adlam, Osmanya, mathematical digits): read like the rest.
- The replaced text keeps everything else as it was written; only the number is replaced.

## Requirements

- **FR-001**: Every Unicode decimal digit is read as the digit it stands for, everywhere redaction looks for phone
  numbers (with or without a country, in the call-id warning too).
- **FR-002**: A text loses at least what the same text with ASCII digits loses, with the same labels. It loses more
  only where FR-003 keeps what 0.5.0 replaced: 0.5.0 read other scripts' digits differently and sometimes took an
  amount, or a number the ASCII form leaves, with a number (a sweep found it in 25 of 50,000 random mixed texts).
- **FR-003**: Only ever adds: nothing 0.5.0 replaced is left; a text with no digits of the newly read scripts is
  redacted exactly as by 0.5.0.
- **FR-004**: No change to the schema, the test files, evaluation or regression.
- **FR-005**: The README says that numbers in any digit script are replaced.

## Success Criteria

- **SC-001**: The 30,150 texts of the measurement: 0 keep a digit of the number (0.5.0: 8,064).
- **SC-002**: Random texts mixing numbers, amounts, times and dates in random scripts (also mixed within a number),
  under 10 settings: each loses at least what its ASCII form loses.
- **SC-003**: The same random texts: no digit 0.5.0 replaced is left; ASCII-only texts identical to 0.5.0.
- **SC-004**: order-agent's saved files: identical to 0.5.0 (no country, PK, US).
- **SC-005**: `git diff` of schema, evaluation and regression over this milestone is empty.

## Assumptions

- Reading a digit by its Unicode value is safe for redaction: a digit is a digit in every script, and the measures
  that keep amounts and times are the same as in ASCII.
- How evaluation reads numbers in other scripts (rules about numbers said) is not changed here; it is a separate
  question, about tests rather than privacy.
