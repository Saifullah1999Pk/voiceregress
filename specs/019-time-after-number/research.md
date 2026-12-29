# Research: A time or a date after a phone number stays

Measured 2026-12-29, offline, against 0.9.0's `store/redact.py` (tag `v0.9.0`), with the scratch script
`m19_measure.py` (not in the repo: it reads order-agent's saved calls).

## The hole

0.2.0's pattern for a number starting with 0 is `0` and then 8 to 14 digits, each separated by at most three spaces,
brackets, dots or dashes. It runs on into the next group:

| Text | 0.9.0 |
| --- | --- |
| `0300 0000001 22:00` | `[phone-A]:00` |
| `0300-0000001. 2026-12-18` | `[phone-A]-12-18` |
| `0300 1234567 9:30 pm` | `[phone-A]:30 pm` |

This happens with or without a country. It was kept as two strict expected failures since Milestone 2, because
Milestone 9 promised that what 0.2.0 replaced stays replaced.

## Design

One stated exception to that promise. A stretch labelled whole loses its last group of digits when all of these hold:
- the group is set apart from the rest by a space or ". ";
- from the group on, a time (`h:mm`, `hh:mm`) or an ISO date (`yyyy-mm-dd`) begins;
- the digits before it are by themselves a phone number to 0.2.0's own patterns.

A phone number holds no ":" and no date, so such a group ends the number before it. An amount ("150 rupees") has no
such sign and stays a known hole.

## Sweeps

- Random texts: numbers of 9 countries (at home, with `+`, E.164; neighbours of the example numbers), times, ISO
  dates, numbers, and words. 8,000 texts under 10 settings (no country and 9 countries), two seeds, 80,000 runs.
  - 16,789 runs changed.
  - Every digit group that 0.9.0 replaced and this version keeps is the first group of a time or a date in the text.
  - My first check for "phone digits newly left" reported 10 runs, but it was wrong: it compared digit strings joined
    across groups ("2026-10-12 18:54" gives "…10121854", which holds the last four digits of an Indian number
    replaced elsewhere in the text). Group by group, nothing.
- order-agent's 14,530 saved texts with a digit: unchanged with no country, PK and US.
- No change to schema, evaluation or regression.

## Tests

The two expected failures for a time and a date now pass, with and without a country. The new tests:
- "9:30 pm";
- two numbers each followed by a time or a date;
- three cases still taken as by 0.9.0, each pinned to 0.9.0's output: a time joined with no space, a time after
  digits that are no phone number by themselves, and a time after a full stop with no space.

Two older tests pinned 0.9.0's output for a date after a number ("[phone-A]-07-19"). They now expect the date to
stay, and the reason is written beside each. The amount case stays a strict expected failure.

Mutations caught: dates not recognised, never cut, the phone check gone, the set-apart check gone.
