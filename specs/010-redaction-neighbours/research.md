# Research: A country's number seen next to other digits

## The hole, measured (2026-12-28)

Milestone 9 takes a number that only the country's numbering plan finds (0.2.0's patterns miss it) only when it is
its whole run of digits. With `region: US`, "415 555 0132" was replaced, but "1 415 555 0132", "table 12 415 555
0132", "415 555 0132 2 pizzas" and "2 4155550132" were left whole, and of "415 555 0132 415 555 0199" the first number
was left. The same in China ("3 138 0000 0000") and Austria ("2 01 234567"). The call-id warning used 0.2.0's
patterns only, so a call id holding "415_555_0132" in a US project was stored without a warning.

The third Milestone 9 minor, one number getting two labels, was not reproduced: 9,500 valid numbers of 12 countries,
each in its national format, got one label each.

## The first build and what the sweeps found

T002 took any part of the best cut that is written as its country writes it (national figures, country code +
national number, or `+`/`00`), with no comma inside. The unit tests passed. The sweeps then found three problems:

- **A quantity swallowed.** In countries whose numbers vary in length, "43 1280651744 150" (Austria) and "49 30
  1234567 2" (Germany) are also valid numbers, and the cut covering the most digits took the 150 or the 2 with the
  number: "[phone-A] rupees".
- **Lists labelled.** In lists of plain numbers ("Totals 510 743 796 841 584"), a piece got a label in up to 6.5% of
  texts (Italy), 2% in the US.
- **Leaks near a date.** "Rs 150 43 667808715 2026-12-18": the cut search preferred a part cutting the date, which was
  then thrown away, so nothing was taken.

The fix: a number carved out of a longer run, or written with its country code and no `+`, must also be grouped as
its country groups it (the group sizes of its national or international format, country code + national number, or
one block). A list is rarely grouped like a phone number, and a quantity after a number is no group of it. The cut
search now skips parts starting inside 0.2.0's matches or cutting a date, so it finds the right cut instead of
dropping a wrong one.

The add-only sweep then found 34 of 44,000 texts where Milestone 9's output was given back: a run that is one whole
number with a date inside ("five five 2026-05-28" in Italy), which Milestone 9 took. The date rule now holds only for
carved numbers; a whole run keeps Milestone 9's rule. All of these are tests now.

## Results (after the fixes)

**order-agent's saved texts** (15,642, `measure_m10.py`): identical to Milestone 9 with no country, with PK and with
US. Nothing given back. Time 2.0 s / 3.1 s / 5.0 s (Milestone 9: 1.8 / 2.9 / 4.8).

**Numbers among other digits** (`sweep_m10.py`, 150 random valid numbers per country and way of writing, each with a
random quantity, table number, amount, time, date or word before and after; 10 countries):

| Written | Milestone 9 left the number | Milestone 10 left it |
| --- | --- | --- |
| National format ("(415) 555-0132", "138 0000 0000") | US 0, CN 64, BR 137, IT 76 of 150; others 0 | 0 everywhere |
| National figures in one block ("4155550132") | US 141, BR 75, IT 72; others 0 | 0 everywhere |
| Country code + number, no `+` ("1 4155550132", "43 1280651744") | 68 to 150 in every country | 0 everywhere |
| `+` international | 0 | 0 |
| Odd groups ("415 5550132") | US 137, BR 137, IT 72, CN 61; others 0-1 | US 132, BR 128, IT 65, CN 54 |

Odd groupings next to other digits stay a hole: no rule tells such a number from a list of amounts. Taken with the
number in the US: a "1" just before ten figures, read as the country code, as the spec says (16 of 150). Otherwise 1
text in 150 at most.

**Digits with no phone number** (900 random lists of amounts, times, dates and order numbers, per country): newly
labelled by Milestone 10, IT 36, DE 4, CN 2, BR 1, US 1, others and no country 0. Italy's are 3-digit groups ("163
141 917 394"), exactly how its 9-digit mobiles are written; a doubt is replaced.

**No country** (every country's example number, 4 ways of writing, 25 contexts each: 24,500 texts): 66 differ from
Milestone 9, all numbers written with `+` (SC-004).

**Add-only** (`addonly_m10.py`, 4,000 random texts of numbers, times, dates, spoken digits, brackets, `+`/`00`,
example numbers and words, each in 11 settings: 44,000): no digit Milestone 9 replaced is left.

The scripts are in the session's scratchpad, not the repository (they read order-agent's saved texts).
