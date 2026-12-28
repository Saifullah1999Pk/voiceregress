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

## The independent review (2026-12-28)

About 420,000 texts swept (all 245 regions for numbers in context; 180,000 random add-only texts in 45 settings;
4,800 two-number texts; 20,000 room names and call ids). It found, each now a test:

- **Critical, add-only broken:** a whole run ending with ")" ("(4155 550132)" in US, "(138 00000000)" in CN) was not
  seen as a whole run, so the grouping rule refused what Milestone 9 took. Fixed (a whole run is from its first group
  to its last); then 0 give-backs.
- **Half a number left:** in fixed-length plans an id before a number can also be a valid number ("order 8821 8123
  4567" in SG gave "order [phone-A] 4567"). Now every valid number sharing digits with a chosen one is taken too, the
  id with it (a doubt is replaced).
- **Country code without "+" in DE, ID, XK, SE:** "4915123456789" is also a valid German national number, so it never
  read as 49 + number. Now also read as international when the digits start with the country's code.
- **A second number whose start 0.2.0's match swallowed** ("order 0300 1234567 415 555 0132" in US gave "[phone-A]
  555 0132"): most of the two-number leaks. Now a number grouped as its country groups it, starting after the start
  of 0.2.0's match, is taken when it runs on past the match by a number's worth of digits (Milestone 9's rule).
- **A "+" inside a carved number** absorbed an amount ("150 +376 312 345"): refused, for carved numbers only. The
  add-only sweep found that applying it to whole runs gave back "43151 +1714 two" (US), so it is not.
- **Untested branches:** three mutations survived; tests added for the date cut, the spoken-digit exemption and the
  "+" refusal. The early return for "+"/"00" numbers stays nearly equivalent: 0.2.0's patterns already take them, and
  the mutant differs only in which label a repeated number gets.
- One example was wrong: "room 22 12 34 56 78" (DK) leaves 78 correctly, since "12 34 56 78" is no valid Danish
  number but "22 12 34 56" is.

Left as minor: the same number written two ways can get two labels where the last ten digits differ ("06 12 34 56
78" and "33 6 12 34 56 78" in FR; "0046 8 12 34 56" and "46 8 12 34 56" in SE). This was there before Milestone 10;
changing the label key would change labels in stored tests, so it is a later decision. A few UUID segments read as
numbers in `has_phone` with a region (12 in 20,000 names in DE); it only drives a warning. Speed: a pathological DE
text (1,500 lines of 63 groups) takes twice Milestone 9's time; real texts 3-15% more.

After the fixes: order-agent's texts identical to Milestone 9 (no country, PK, US); add-only 0 of 176,000 (two
seeds); FR-001 writings 0 leaks in the 10-country sweep; no country: only `+` numbers differ (66 of 24,500). The
claim "newly labelled lists unchanged" held only for this file's plain lists in 10 countries; the second review
measured more (below).

## The second review (2026-12-28)

About 141,000 texts in all 245 regions. No give-back against Milestone 9; output sound (every character kept or in
exactly one label, 21,000 texts rebuilt); each fix's revert fails a test. Found, each now a test:

- **Important, a leak the first fixes brought back:** "table 5 00.+44 20 7946 0958" (GB). A "." or "," before "+"
  glued the groups, so no number could start at its "+"; the first build took it only through "00.+44 ...", which
  the "+" refusal stopped. Now a "+" always starts a number; this also closes an older hole with no country
  ("1.+44 20 7946 0958", "150,+44 20 7946 0958").
- **Important, the overlap rule took neighbours:** "call 34 41 23 45 38.07" (DK) took the price, "Rs 150 6123-4567"
  (PA) the 150. Now only a reading covering as many digits as the chosen number is taken with it (the cut cannot tell
  them apart, "8821 8123" and "8123 4567"), and no carved number holds a decimal or a time ("38.07").
- **Minor, the 4-digit threshold for a second number** was not pinned, and it left digits: "+975 2 345 678 2 345 678"
  (BT) gave "[phone-A] 678", and a Singapore number spoken twice left its last digit. The second number is valid and
  grouped as its country groups it, so it now runs on past the match by any digits. 0.2.0's own patterns still take
  a quantity right after a number ("0300 1234567 2 pizzas" gives "[phone-A] pizzas", as in Milestone 9).
- **Minor:** the spoken branch of the international reading untested (test added); `_as_its_country_writes` is
  now cached, since a pathological German text took 2.4 times Milestone 9's time.

Over-redaction, measured with the review's own mix (24,500 random texts with no phone number, all 245 regions,
`revnow/over.py`): more replaced than Milestone 9 in 637 (2.6%); against the first fixes, more in 128 and less in
191. On this file's plain lists in 10 countries the numbers above stand (Italy 4%, others under 0.5%).

After these fixes: order-agent's texts identical to Milestone 9 (no country, PK, US; faster than Milestone 9 with a
country, thanks to the cache); add-only 0 of 176,000 (two seeds); FR-001 writings 0 leaks in 10 countries; no new
leak or label against the first fixes in the 10-country sweep; no country: only `+` numbers differ (66 of 24,500).
