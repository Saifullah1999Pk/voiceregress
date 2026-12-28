# Implementation Plan: One number, one label

**Architecture:** all in `store/redact.py`, in how a replaced phone number is given its label; what is replaced does not
change. A replaced place gets keys instead of one key. The first is 0.4.0's, its last ten digits as written. The
second, when the numbering plan reads the place as one valid number (written with `+` or `00`, or a number of the
project's country), is the last ten digits of that number written with its country code. The label of the first key
already known is taken; else a new letter. Every key of the place is then remembered for that label, but a key
already known keeps its label. Because the 0.4.0 key is always looked up first and never moved, two places that
shared a label in 0.4.0 still share it (FR-002). Letters count labels made, not keys. `_valid` becomes `_number`
(the parsed valid number, or nothing), so a number is read the same way when cutting and when labelling.
**Spec:** `specs/012-one-label/spec.md`. **Constitution check:** passes. Store only, the core imports nothing new
(II); privacy by default unchanged, since what is replaced is the same (VII); test-first (IV); the claims come from
counted sweeps (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `_number(part, region) -> phonenumbers.PhoneNumber \| None` (a valid number, as `_valid` read it); `_valid` uses it; `_keys(part, region) -> tuple[str, ...]` (0.4.0's key first, then the international one if valid and different); `_Labels._label(kind, *same)` takes the label of the first known key; letters from a count of labels made per kind; `_digits` removed |
| `tests/test_redact.py` | one number written five ways in FR, DE, SE, CH, HU with the country; a different number gets the next letter; without a country as 0.4.0 (two labels for home and `+` forms; "(0)" joined); across a whole call (caller's line, agent's line, tool arguments); pairs 0.4.0 joined stay joined; a number that is not valid keyed as written |
| `README.md` | "Personal data": one number keeps one label with the country; a call imported again can get other letters |
| `specs/012-one-label/research.md` | the prototypes, the sweeps (SC-001 to SC-004), the review |

## Review focus

1. A split: any input where two places 0.4.0 labelled alike now differ (the order keys are looked up and remembered).
2. Letters: a merged number must not use up a letter (`[phone-A] [phone-A] [phone-B]`, not `[phone-C]`).
3. Different numbers joined: a key from the numbering plan meeting a different number's key as written.
4. Numbers read digit by digit, with "double", in Arabic-Indic or full-width figures: keyed from their digits as today.
5. Speed: parsing each replaced place once more (order-agent's texts and the 40,000-digit test).
