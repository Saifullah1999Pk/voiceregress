# Research: Phone numbers in every digit script

All measurements 2026-12-29, offline, against 0.5.0's `store/redact.py` (tag `v0.5.0`), with the scratch scripts
`m13_hole.py` and `m13_measure.py` (not in the repo: the second reads order-agent's saved calls).

## The hole

Unicode has 68 scripts of decimal digits (680 characters, category `Nd`). Redaction read 4 as figures: ASCII,
Arabic-Indic, Extended Arabic-Indic (Urdu, Persian) and full-width. Texts: the example mobile and landline numbers of
8 countries (India, Nepal, Bangladesh, Pakistan, France, the US, Thailand, Egypt) in three writings each, and two
Pakistani texts. Each was used only where its ASCII form is fully replaced, under no country and those 8, and then
written in each of the other 64 scripts. Result: 8,064 of 30,150 texts kept digits of the number, 126 in every one of
the 64 scripts. The regular expressions already matched those digits as `\d`, but the patterns' literal "0"
(`0300 1234567`) and the numbering plans saw only figures.

## Design

`_PLAIN`, the table that turns one character into one other, now maps every `Nd` character to its figure. It is built
once at import from `unicodedata` (0.18 s), so a future Unicode version's new scripts come with Python. Superscript and
circled digits are not decimal digits and stay as they are.

The first sweep found that this alone gave back digits in 25 of 50,000 random mixed texts. Reading Lao digits
differently, 0.5.0 sometimes took an amount next to a number with it ("3,523" between two numbers), and once the end of
a number that the ASCII form leaves ("(201) 555-0123" after a Thai number in `DE`). So for a text holding digits of a
newly read script, 0.5.0's reading is applied too, and both are replaced. A stretch that grows that way gets one label.
A text without such digits takes only the usual path.

## Sweeps (SC-001 to SC-004)

- **SC-001**: the 30,150 texts above: 0 keep a digit of the number (0.5.0: 8,064).
- **SC-002 and SC-003**: random texts of numbers of 9 countries, amounts, times, dates and words. A quarter are in
  ASCII, nearly half in one random script, the rest with every digit in a random script. 10,000 texts under 10 settings
  (no country, PK, IN, US, FR, TH, BD, NP, EG, DE), two seeds, 100,000 runs:
  - each loses at least what its ASCII form loses: all 100,000;
  - no digit 0.5.0 replaced is left: all 100,000;
  - the 26,070 ASCII-only runs are identical to 0.5.0.
- **SC-004**: order-agent's 2,222 saved files with no country, PK and US: identical to 0.5.0, at the same speed.
- **SC-005**: no change to schema, evaluation or regression.

## Tests

129 new tests in `tests/test_redact.py`, most of them one per script:
- a number in each of the 68 scripts, with and without a country, cut into two numbers where it should be;
- one label for a number and its ASCII form;
- texts in 6 scripts (2 outside the Basic Multilingual Plane) under 3 settings, redacted as their ASCII form;
- mixed scripts within a number;
- superscript and circled digits left alone;
- the call-id warning;
- what 0.5.0 replaced in a Lao text;
- 300 random mixed texts.

Before the change, 86 failed. One test was changed when 0.5.0's replacements were kept, from "exactly as the ASCII form"
to "at least what the ASCII form loses"; the reason is written in the test.

## Not in this milestone

- Evaluation (rules about numbers said) reads numbers in other scripts as it did; that is about tests, not privacy.
- Found while writing these tests, for Milestone 14: with a country, a valid home number written without its trunk 0
  is not replaced. In India "98765 43210" and "9876543210" are left, and "098765 43210" is replaced. In Pakistan
  "3001234567" is left, though "300 1234567" is caught by a 0.2.0 pattern.
