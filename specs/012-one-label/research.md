# Research: One number, one label

All measurements 2026-12-29, offline, against 0.4.0's `store/redact.py` (tag `v0.4.0`), with the scratch scripts
`m12_measure.py` and `m12_cross.py` (not in the repo: they read order-agent's saved calls).

## The hole

A replaced number's label stood for its last ten digits as written. "+33 6 12 34 56 78" ends in `3612345678`, and
"06 12 34 56 78" is `0612345678`: two labels. Every country whose numbers have fewer than ten digits after the country
code meets this, unless the number keeps its leading 0 (Italy). With the example numbers of Google's numbering plans
(a mobile and a landline per country), each written nationally and internationally in one text, with the country
named: 365 of 489 pairs got two labels, in 191 countries. Pakistan, the US, the UK and Italy were not touched, which is
why order-agent's calls never showed it.

## Designs tried

| Key of a replaced number | One number, one label (country named) | Different numbers, one label | 0.4.0's shared labels split |
| --- | --- | --- | --- |
| 0.4.0: last ten digits as written | 577 of 978 | 0 | - |
| Digits without the country code, leading zeros dropped | 978 of 978 | a Swiss and an Italian number ("+41 21 234 56 78", "+39 02 1234 5678"); a Swiss and a Swedish one | 134 of 45,000 texts ("+46701234567" and "46701234567" without a country) |
| Last ten digits with the country code, if valid; else as written | 978 of 978 | none new from the dropped zeros | "+33 (0)6 12 34 56 78" and "06 12 34 56 78" without a country (0.4.0 joined them by their digits) |
| **Both keys, as written first** (chosen) | 978 of 978; 3,285 of 3,305 with five writings | 0 of 21,508 in one country; 0 of 15,392 random valid numbers of two countries | 0 by construction, and 0 in 120,000 texts |

The chosen key: a replaced place has its 0.4.0 key and, when the numbering plan reads it as one valid number, the last
ten digits of that number with its country code. It takes the label of the first key already seen. Every key is then
remembered for that label, but a key seen before keeps its own. So any two places with the same 0.4.0 key get the
label that key was first given: nothing 0.4.0 joined is split. A merged number does not use up a letter.

## Sweeps (SC-001 to SC-004)

- **SC-001**: example numbers of every country, written five ways (with `+`, `00`, the country code alone, at home, and
  with "(0)" where the home form starts with 0), every pair in one text, with the country: 3,285 of 3,305 pairs given
  one label (0.4.0: 1,599, 48%). The 20 others are "(0)" forms no one writes: Congo and Gabon, whose leading 0 is part
  of the number, and Hungary, whose home prefix is "06". Every real writing: 100%. Without a country: 1,952 of 2,439
  (0.4.0: 1,478). The rest are home forms, which need the country.
- **SC-002**: two different valid numbers of one country, in four writings against home and `+` forms: 0 of 21,508
  share a label (0.4.0: 0).
- **SC-003**: random texts mixing numbers of 14 countries (in the five writings, half of them a neighbour of the
  example number) with amounts, times and words, under 15 settings (no country and 14 countries): 120,000 texts (two
  seeds). The replaced text is 0.4.0's in every one. Splits: 0. Joined: 196, for example "0046701234567" and "+46 (0)70
  123 45 67".
- **SC-004**: order-agent's 2,222 saved files (reports and eval results), one label set per file as `import` uses per
  call: every label is 0.4.0's, with no country, PK and US. Time: the same (2.3 s, 2.7 s, 3.0 s).
- **SC-005**: no change to schema, evaluation or regression.

Different numbers of two countries can share a label when their last ten digits, written with their country codes,
are the same ("+54 9 11 2345-6789" and "+55 11 2345 6789"). 0.4.0 does this already for numbers written with `+`; the
home form now meets it too. Among the numbering plans' example numbers, which reuse "12345678", 13 of 15,519 pairs
(0.4.0: 6); among random valid numbers 0 of 15,392. Some of the 13 are right: "041 2345678" in Australia is the
Australian "+61 412 345 678", whatever country it was generated for. A full international key would end this, but it
would split what 0.4.0 joined without a country ("0300 1234567" and "+92 300 1234567"), so it is not used.

## Review

An independent review (fuzzing 0.4.0 against this version: 27,000 random sequences, 257,000 replaced places, no
country and 25 countries, user patterns of the kind "phone", values in keys, lists and JSON; 12,240 cases in all 68
Unicode digit blocks; 6,248 order-agent files with no country, PK, US, FR and GB) found 0 splits, 0 changes in what
is replaced, 0 letters skipped and 0 errors. Its findings, each acted on:

- **Two mutations no test caught**: remembering keys only when a label is new (it split "+33 (0)6 12 34 56 78" from
  "06 12 34 56 78" without a country, which 0.4.0 joined), and keying by the whole international number (it gave
  "62 812-345-678" and "0812-345-678" in `ID` two labels). A test for each; each mutation now fails it.
- **Joins through a chain**: in `FR`, "06 12 34 56 78" and "+39 06 1234 5678" share 0.4.0's key as written; the French
  number's other writings now join them too (0.4.0: A, B, B; now A, A, A). Undoing it would split what 0.4.0 joined,
  so it is written down in the README instead. Among the numbering plans' example numbers, which reuse digits: 15 of
  238,520 ordered pairs; among random valid numbers: 0 of 40,000 sequences.
- **Docs**: the README said a number always gets two labels without a country; not where the country code ends in 0
  ("+60 12-345 6789" and "012-345 6789"), so "can get". The spec gave the wrong reason for the ten-digit cut; fixed.
- **Speed**: each replaced place was parsed again. `_number` is now cached. 3,000 numbers in one text, first run:
  1.3 s with `+33` in `FR` (0.4.0: 2.2 s; before the cache 2.6 s), 1.0 s for home forms (0.4.0: 1.7 s).

Side note, not this milestone: neither version replaces a number in Devanagari digits ("०६१२३४५६७८").

## Tests

20 new tests in `tests/test_redact.py` (two from the review). 9 failed before the change; the other 9 pin what must not change (one, on the order keys are looked up in, was written after the code and checked by mutation). Six mutations of the new code were each caught:
looking the international key up first, overwriting a key's label, letters counted by keys, only the international key,
no country passed, only the written key.
