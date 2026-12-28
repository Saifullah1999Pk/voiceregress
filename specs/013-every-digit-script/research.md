# Research: Phone numbers in every digit script

All measurements 2026-12-29, offline, against 0.5.0's `store/redact.py` (tag `v0.5.0`), with the scratch scripts
`m13_hole.py` and `m13_measure.py` (not in the repo: the second reads order-agent's saved calls).

## The hole

Unicode has 68 scripts of decimal digits (680 characters, category `Nd`). Redaction read 4 as figures: ASCII,
Arabic-Indic, Extended Arabic-Indic (Urdu, Persian) and full-width. Texts: the example mobile and landline numbers of
8 countries (India, Nepal, Bangladesh, Pakistan, France, the US, Thailand, Egypt) in three writings each, and two
Pakistani texts. Each was used only where its ASCII form is fully replaced, under no country and those 8, and then
written in each of the 67 other scripts. Result: 8,064 of 30,150 texts kept digits of the number: 126 in each of 64
scripts, none in the three 0.5.0 already read. The regular expressions already matched those digits as `\d`, but the patterns' literal "0"
(`0300 1234567`) and the numbering plans saw only figures.

## Design

The table that turns one character into one other now maps every `Nd` character to its figure. It is built from
`unicodedata` the first time a text is redacted (0.2-0.3 s), not at import, so a command that redacts nothing does not
pay for it. A future Unicode version's new scripts come with Python: 3.14's Unicode 16 has 76 digit scripts, so the
same text can be redacted more fully there than on 3.12. Superscript and
circled digits are not decimal digits and stay as they are.

The first sweep found that this alone gave back digits in 25 of 50,000 random mixed texts. Reading Lao digits
differently, 0.5.0 sometimes took an amount next to a number with it ("3,523" between two numbers), and once the end of
a number that the ASCII form leaves ("(201) 555-0123" after a Thai number in `DE`). So for a text holding digits of a
newly read script, 0.5.0's reading is applied too, and both are replaced. A stretch that grows that way gets one label.
A text without such digits takes only the usual path. An earlier stretch whose every digit the new reading already
replaces is left out, so it never joins two labels (the review).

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

## Review

An independent review fuzzed 24,000 random mixed-script texts (4 seeds, 20 settings), 6,000 natural texts, 20,000 with
odd characters (lone surrogates, combining marks, zero-width and right-to-left marks, digits outside the Basic
Multilingual Plane, non-decimal digits) and 3,000 whole calls. It found nothing raised, no digit left that 0.5.0 or the
ASCII form replaced, and no change where no new digits are. Its findings, each acted on:

- **Quadratic merge (Important)**: joining the two readings looked at every stretch for each merged one: 16,000
  numbers in Devanagari took 11.5 s (ASCII 0.2 s). Now one walk through both lists; a test with 16,000 numbers must
  finish in 5 s.
- **Labels joined for nothing**: where 0.5.0's reading covered no digit more, it could still join two labels ("༠
  3456789030012 3 4 5 6 7 4 9-8" in `CN`: one label, two in ASCII). Such stretches are now left out; a test.
- **An untested branch**: giving one label to every stretch once 0.5.0's reading adds digits survived the tests; a
  test in Myanmar digits now fails it.
- **Import cost**: the table was built at import (about 260 ms on every command); now on first use.
- **Unicode version**: the test of 68 scripts failed on Python 3.14; it now asks for at least 68.
- **Docs**: the count of scripts above, a test comment whose example did not reproduce, and the constitution's number
  for test-first in the plans of Milestones 12 and 13.

After the fixes the sweeps were run again with the same results. The review's fuzzer, on a new seed, found no
failure in 6,000 texts.

## Tests

133 new tests in `tests/test_redact.py`, most of them one per script:
- a number in each of the 68 scripts, with and without a country, cut into two numbers where it should be;
- one label for a number and its ASCII form;
- texts in 6 scripts (2 outside the Basic Multilingual Plane) under 3 settings, redacted as their ASCII form;
- mixed scripts within a number;
- superscript and circled digits left alone;
- the call-id warning;
- what 0.5.0 replaced in a Lao text;
- 300 random mixed texts;
- from the review: two numbers in Devanagari, a reading that adds no digit, numbers elsewhere when one adds some,
  16,000 numbers in Devanagari in under 5 s.

Before the change, 86 failed. One test was changed when 0.5.0's replacements were kept, from "exactly as the ASCII form"
to "at least what the ASCII form loses"; the reason is written in the test.

## Not in this milestone

- Evaluation (rules about numbers said) reads numbers in other scripts as it did; that is about tests, not privacy.
- Found while writing these tests, for Milestone 14: with a country, a valid home number written without its trunk 0
  is not replaced. In India "98765 43210" and "9876543210" are left, and "098765 43210" is replaced. In Pakistan
  "3001234567" is left, though "300 1234567" is caught by a 0.2.0 pattern.
