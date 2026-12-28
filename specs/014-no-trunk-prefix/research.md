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

Chosen: with the country named, a valid number of that country written without its trunk prefix is taken when it is
all of its run of digits, has at least 8 digits, and is grouped as the international format groups it, or in one
block (spoken digits have no grouping to see).

## Sweeps (SC-001 to SC-004)

- **SC-001**: 24 of the 428 writings left (now 423), all the 12 short numbers above. Every writing of 8 digits or more
  is replaced.
- **SC-002**: random texts mixing numbers of 11 countries (at home, with `+`, without the code and the 0, in one block,
  E.164; half of them a neighbour of the example number) with amounts, times, dates and words. 10,000 texts under 12
  settings (two seeds), 120,000 runs: no digit replaced before is left. 1,180 runs changed.
- **SC-003**: order-agent's 14,530 saved texts with a digit: only the transcript above changes with `PK`, and nothing
  with no country or with `IN`.
- **SC-004, the cost**: 5,000 random lists, each under 9 countries. The lists were: amounts, 10-digit ids ("order
  3217357213"), an amount with items and a table, 3-digit code groups, and two numbers of 4-5 digits. What is newly
  labelled:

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

  Each of these is, digit for digit, a valid number of the country written without its 0. A ten-digit id is replaced,
  as a doubt is. The lists of amounts are those of exactly two numbers ("39714 61161" in India). No list of three or
  more, and no money amount with words around it, is touched in any country. Without a country nothing changes.
- **SC-005**: no change to schema, evaluation or regression.

## Tests

17 new tests in `tests/test_redact.py`:
- India, Pakistan, the UK, Nigeria and Turkey numbers without the 0, grouped and in one block;
- one label for the same number without the 0, with `+` and at home;
- an agent reading back ten digits;
- left alone: a list in India, a number next to other digits, a number grouped oddly, no country, a German amount, and a
  short Swedish landline.

10 failed before the change. Four mutations were each caught: no `alone`, no one-block writing, no grouping, any
grouping.
