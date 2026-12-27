# Research: Redaction v2

## The numbering plans, before building (2026-12-27)

`phonenumbers` 9.0.46 (Google's libphonenumber, offline). With the country given, it tells the parts of a run apart
where Milestone 2's patterns could not: `03001234567` and `03017654321` are valid in PK, `030012345670301` is not;
`4155550132` is valid in US, `13800000000` in CN. Amounts, times and dates tried are not valid PK numbers (`1450`,
`2250`, `1700150`, `1450650250`, `2200`, `20261218`). A London number written the British way (`020 7946 0958`) is not
a valid PK number; so a run that no cut makes valid must still go through 0.2.0's patterns, or such numbers would be
left in a project set to PK. That is also why the list of times (`09 00 10 00 11 00`) stays replaced: decided, and the
spec amended (a doubt is replaced). The Dubai pair in `KNOWN_HOLES` (`04 123 4567`) is no valid number in AE either;
the test now uses real-format Dubai numbers.

## The cut

A run is digit groups (figures, or digits spoken one by one, "double"/"triple" included) joined by space, comma, dot,
dash or brackets. The cut covering the most digits with valid parts wins, then fewer parts, then the earliest; a part
may only end where the groups are apart (a space, dash or bracket: never inside "1,500" or "2.45"). Valid parts are
labelled; everything else goes through 0.2.0's patterns unchanged.

## On order-agent's saved texts (T005, SC-003)

Every distinct string with a number in order-agent's `reports/` and `evals/results/`: 15,642 (Milestone 2 counted
7,929 transcript texts; this takes every string). 0.2.0's redaction against this one, with no country and with PK,
3.8 s for both.

- **No country:** 0 differences from 0.2.0 (FR-001).
- **PK, first build:** 12 differences. Six were gains: the made-up callback number written `3,000,000,000` or
  `3000000000` (300 0000000), which 0.2.0 left in the text, is now replaced. Six were bugs, fixed test-first:
  - ids lost digits from their middle (`15809ba8-5765-5086-...` -> `15809ba8-[phone-A]e0-...`): a run may not start
    after a word and a dash, and a group of figures may not touch a letter, as in 0.2.0;
  - a number read with zeros to spare ("zero three zero zero zero ... zero") left "zero zero zero" in the text, where
    0.2.0 replaced it all. The check that should have caught it compared only figures; it now counts spoken digits.
    Digits read one by one right next to a valid number now go with it.
- **PK, after the fixes:** 6 differences, all the callback number above, now replaced. No digit of a number 0.2.0
  replaced is left in any text, figures or words, and no text has more digits left than 0.2.0 left.

A run of 300 numbers and 500 single digits is cut in 0.24 s.

## The independent review, and a stricter design (2026-12-27)

The first build passed every test and order-agent's texts, and the review still found it wrong, with its own
sweeps (libphonenumber's example numbers of every country, 20,000 random numbers next to amounts, random lists):

- With no region, decimals ("0.05, 0.15") were read as numbers with the international prefix 00: digits joined across
  decimal points were taken for it. FR-001 broken for everyone.
- With a region, the tie-break picked the later cut ("0300 0312345 1500" left "0300"; 454 of 20,000 random texts left
  digits 0.2.0 removed), and a valid tail stranded the head of a foreign number ("(415) 555-0132 250" left "(415)").
- With a region, lists of amounts, ranges and dates became labels (half of 3,000 random lists), because a number was
  carved out of any run; and absorbing loose digits took quantities ("0300 1234567, 2 biryani").

The same lesson as Milestone 2: a cut that decides freely trades one hole for another. Redesigned so that 0.2.0's
matches are the floor: within a run, the plan may only split what 0.2.0 found into valid numbers and let go whole
groups of two or more figures after the last one; anything else keeps 0.2.0's answer. A new number needs its whole run
to be one valid number. International only when written with `+` or `00`. Ties to the earliest parts. No part ends
where a decimal, thousands group or time goes on. Runs over 64 groups keep 0.2.0's answer (40,000 digits: 0.15 s).
Every case of the review is a test now, with two seeded random checks (400 numbers next to amounts and times: nothing
left; 300 lists of amounts, ranges and dates: unchanged).

On order-agent's 15,642 texts after the redesign: no region, 0 differences from 0.2.0; PK, the same 6 differences
(the callback number, now replaced); no digit 0.2.0 replaced is left. The claim holds for these texts and the
review's sweeps; it is not proved for every text, which is why 0.2.0's answer is the floor.
