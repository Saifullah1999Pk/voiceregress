# Implementation Plan: A country's number seen next to other digits

**Architecture:** all in `store/redact.py`, inside Milestone 9's `_run_parts`. Today a run that 0.2.0's patterns did
not touch gives a number only when the best cut is the whole run; a run they touched gives only numbers that start
inside one of their matches. Both keep that, and both now also keep any part of the best cut that is *written as its
country writes it*: its figures equal those of its national format (trunk prefix included, Milestone 9's
`_as_its_country_writes`), or its country code followed by its national significant number ("1 415 555 0132",
"92 300 1234567"), or it is written with `+`/`00` in front. A part with a comma inside is not (a list). Digits
around such a part stay outside it, so they stay in the text. Kept parts are added to 0.2.0's matches as in Milestone
9 (union, add-only), and labelled one per number where the stretch is exactly valid numbers. `has_phone(text,
region=None)` becomes "would `_phones_out` with this region change the text"; import passes `config.redact.region`;
the recorders call it as today. **Spec:** `specs/010-redaction-neighbours/spec.md`. **Constitution check:** passes:
core only, no new dependency (II); deterministic, offline (III); test first (VI); privacy by default, add-only (VII).

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `_as_its_country_writes(written, region)` also accepts country code + national number; `_run_parts` keeps such parts in any run; `has_phone(text, region=None)` |
| `cli/main.py` | `has_phone(call.call_id, config.redact.region)` |
| `tests/test_redact.py` | the user stories' cases with their region; add-only property against Milestone 9's output on random texts |
| `tests/test_cli.py` | the call-id warning with a region-only number |
| `README.md` | "Personal data": the holes list updated |

## Review focus

1. Over-redaction: lists of amounts, order numbers or times that read as a valid US/DE/AT/CN number, now taken.
2. A part carved next to a 0.2.0 match whose labels must stay one per number, and the same number's label reused.
3. Country code without "+": "1" or "92" that is really a quantity before a national number.
4. With no region: only `+`/`00` numbers differ from Milestone 9.
5. Speed: no extra parsing on runs that cannot hold a valid number.
