# Research: Home numbers written without their trunk prefix

All measurements 2026-12-29, offline, against `main` after Milestone 13 (`store/redact.py` at d89a2d9), with the
scratch scripts `m14_hole.py` and `m14_measure.py` (not in the repo: the second reads order-agent's saved calls).

## The hole

The example mobile and landline numbers of every country whose home writing has a trunk prefix (111 countries, 214
numbers) were written without it in two ways: grouped as the international format groups the number after the code
("98765 43210" from "+91 98765 43210"), and in one block ("9876543210"). With the country named, "Call ... please"
left 423 of these 428 writings. The other 5 were caught by 0.2.0's patterns ("301 2345678" in Pakistan). In India a
mobile number is mostly written this way. order-agent's saved texts hold one case, in an eval transcript: "We'll call
you back at 3000000###" kept the number with `PK`.

## Designs tried

Taking a number without its trunk prefix wherever the numbering plan says it is valid, also carved out of a longer run
of digits, closed the hole (0 of 428 left). But it gave a label to 37% of random lists of numbers in India, and took
numbers out of lists of amounts ("39714 [phone-A] 51618").

The prototype that requires the number to be all of its run (`alone`) also closed the hole, and labelled 20%. What it
took was 10-digit ids, pairs of numbers that make a valid mobile ("91031 24618") and, in Germany, single amounts:
"30498 rupees" is a valid German number without its 0. A floor of 8 digits ends the last: German landlines can be 5
digits after the 0. Below 8 digits, 12 of the 214 example numbers are left (7-digit landlines in Sweden, Ireland,
Bulgaria and others; 6 digits in Saint Pierre and Miquelon), which people rarely write without the 0.

The independent review then found that a number word after a full stop joins the run ("4803493. One more thing"):
it let amounts through as one block, eating the word, and kept the numbers this milestone is for from being seen ("My
number is 9876543210. One more thing"). It also measured the cost in all 106 countries with a trunk prefix, not just
9. That showed decimals, dotted amounts and dates in one block taken, and 8-9-digit amounts in one block taken in 19%
of texts across 97 countries. So the rule changed.

Chosen: with the country named, a valid number of that country written without its trunk prefix is taken when:
- no other figures stand in its run (words may, so "9876543210. One more thing" is seen and the word stays);
- it has at least 8 digits;
- it is grouped as the international format groups it, or written as one block from 10 digits;
- it is not a decimal, a time or a date ("98765.43210", "54.827.836", "20241229", "29122024").

## Sweeps (SC-001 to SC-004), after the review's fixes

- **SC-001**: of the 428 writings, every grouped one of 8 digits or more (202) and every one-block one of 10 digits or
  more (38) is replaced. Left: one-block writings of 8-9 digits (164: French "612345678", which people write with
  the 0 or grouped) and the 12 numbers under 8 digits, both ways (24).
- **SC-002**: random texts mixing numbers of 11 countries (at home, with `+`, without the code and the 0, in one block,
  E.164; half of them a neighbour of the example number) with amounts, times, dates and words: 10,000 texts under 12
  settings (two seeds), 120,000 runs, and the review's fuzzer on a new seed (16,000 runs). No digit replaced before is
  left.
- **SC-003**: order-agent's 14,530 saved texts with a digit: only the transcript above changes with `PK`, and nothing
  with no country or with `IN`.
- **SC-004, the cost**: everything newly taken is, digit for digit, a valid number of the country written without its
  0, so it cannot be told from one; a doubt is replaced.
  - **The review's texts** (106 countries, 200 of each kind): taken are 8-9-digit amounts with spaces between
    thousands ("Total 54 827 836 dong") in 572 of 21,200 texts, in 45 countries (most in Vietnam, Sri Lanka,
    Romania); three 3-digit codes in 554, in 27 countries; four 2-digit items in 222, in 4 countries (Algeria,
    Belgium, Sweden, Turkmenistan); one 8-digit amount in one block (Vietnam, whose numbers are so written). Taken
    nowhere: dates in six writings, decimals, dotted amounts, times with amounts.
  - **Random lists** (5,000, each under 9 countries; newly labelled):

    | Country | 10-digit ids (958) | Two numbers (764) | Lists of amounts (1,506) | Amount, items, table (1,002) | Code groups (770) |
    | --- | --- | --- | --- | --- | --- |
    | IN | 708 | 264 | 86 | 0 | 0 |
    | DE | 778 | 72 | 27 | 0 | 0 |
    | PK | 376 | 4 | 0 | 0 | 0 |
    | GB | 294 | 1 | 0 | 0 | 0 |
    | BD | 161 | 0 | 1 | 0 | 0 |
    | TR | 133 | 0 | 0 | 0 | 0 |
    | PH | 99 | 1 | 0 | 0 | 0 |
    | NG | 84 | 0 | 0 | 0 | 0 |
    | EG | 40 | 0 | 0 | 0 | 0 |

    The lists of amounts taken are those of exactly two numbers that together make a number ("39714 61161" in India).
- **SC-005**: no change to schema, evaluation or regression.

## Review

The independent review (FR-002 fuzz: 60,000 runs, 0 given back; 37,499 shared labels, 0 split; every country's
example numbers of 8 digits or more, 404 of 404 with one label) found:

- **Important, a number word joined the run**: it skipped the grouping check and the floor ("The total is 4803493. One
  more thing" in `DE`), and kept numbers from being seen ("My number is 9876543210. One more thing"). Now a number
  without its 0 is always grouped, and only figures beside it in the run refuse it.
- **Important, the cost claim was false outside 9 countries**: decimals, dotted amounts, dates and 8-9-digit amounts
  in one block were taken. Now refused, and the cost above is measured in all 106 countries.
- **Minor**: a check that could never change the outcome (now gone, with the number-word shortcut it made redundant);
  weak tests (an 8-digit number at the floor, now a test; every case above is a test); Argentina's "11 15 2345 6789"
  is still left (the 15 is no part of the number), written down here.

One full run of the suite had one failure that did not come back in six more (two of them in parallel); the speed
tests here have a wide margin (0.35 s of 5 s).

## Tests

31 new tests in `tests/test_redact.py`:
- India, Pakistan, the UK, Nigeria and Turkey numbers without the 0, grouped and in one block;
- one label for the same number without the 0, with `+` and at home;
- an agent reading back ten digits;
- left alone: a list in India, a number next to other digits, a number grouped oddly, no country, a German amount, and a
  short Swedish landline;
- from the review: amounts and numbers followed by a number word, a decimal, a dotted amount, dates, 8-9-digit amounts
  in one block, numbers next to words, and an eight-digit number at the floor.

10 failed before the change, and the review's cases before their fixes. Mutations each caught: figures beside ignored,
words counted as figures, decimals or dates allowed, floor 9, one date form only, no one-block writing, no grouping.
