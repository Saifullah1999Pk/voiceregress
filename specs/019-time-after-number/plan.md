# Implementation Plan: A time or a date after a phone number stays

**Architecture:** in `store/redact.py`, at the end of `_stretches`. A stretch labelled whole (one label for the
stretch, as 0.2.0 does) whose last digit group is set apart by whitespace or ". ", and is followed in the text so that
from that group on a time (`\d{1,2}:\d{2}`) or an ISO date (`\d{4}-\d{1,2}-\d{1,2}`) begins, is cut before that
separator, if `_PHONE` matches the digits before it whole. Both readings (Milestone 13) go through `_stretches`, so
both are cut alike. **Spec:** `specs/019-time-after-number/spec.md`. **Constitution check:** passes. Store only (II);
privacy (VII): the one exception to "only ever adds" is stated, narrow, and measured; test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `_TIME_OR_DATE`; `_cut_before_time(plain, start, end) -> int`; used in `_stretches` |
| `tests/test_redact.py` | the time and date holes closed (with and without a country); "9:30 pm"; the amount hole still open; a time joined with no space taken; random texts: no phone digit left |
| `README.md` | the hole: amounts only |
| `specs/019-time-after-number/research.md` | the sweeps, the review |

## Review focus

1. A digit of a phone number given back: a number that really continues with a group that looks like an hour.
2. Stretches holding several numbers; labels.
