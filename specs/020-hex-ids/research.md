# Research: Digits inside a hexadecimal id are no phone number

Measured 2026-12-29, offline, against 0.10.0's `store/redact.py` (tag `v0.10.0`), with the scratch script
`m20_measure.py` (not in the repo: it reads order-agent's saved calls).

## How it was found

The released 0.10.0 was tested end to end on ai-receptionist: three LiveKit recordings were imported and checked,
the two approved transcript tests replayed (2 of 2 passed, three times; 0.1.0 the same), and Saif's two approved audio
tests played through LiveKit's gateway (Deepgram still hears "pickup" and "thigh", exit 1).

One import warned that its call id `call-729e9f94-099b-4703-8ca7-7bc37f49b098-20261223-174135` holds a phone number.
0.2.0's pattern for a number starting with 0 does not look at the character before it, so it read `098-20261223` as a
number. Every version since 0.2.0 does this. In ai-receptionist's 14,530 saved texts with a digit, 13 had part of a
hex id replaced.

## Design, and two reviews

The first build took an id to be a run of hexadecimal characters and dashes holding 16 or more of them, and dropped
a match that began after a letter a-f inside one. Its own sweep found that this left numbers written right after an
id ("…3fc3c2f073 (11) 2345-6786"), so the part of a match after the id was kept. The independent review then found two
critical leaks and one important one:

- **Critical**: a number joined to an id by "-" or "/" counted as part of the "id", so it was given back, often whole
  ("`<uuid>-923001234567`", "`/calls/7bc37f49b098/03001234567`"). A call id holding a number no longer warned.
- **Critical**: after an id the search jumped to the run's end, so a later match was dropped whole, also its digits
  outside the run ("`498f75488524702309d418c72f0412 345 678`").
- **Important**: the 16 characters counted the number's own digits, so five letters glued to a number made an "id"
  ("`decaf03001234567`").

The rule was rewritten around one exact shape: a UUID, 8-4-4-4-12 hexadecimal digits, with no hexadecimal digit (or
hexadecimal digit and dash) before it and none after it. Only digits inside it are given back. What a match takes
outside it stays taken, but a part that is only a date ("-20261223" after a call's UUID). The search goes on after
the match. The reviewer's sweeps of the rewrite found one more case: 32 hexadecimal digits with no dashes can be a
number glued to 22 of them ("061234567801f55af349ce644f720089"). Such blocks are therefore no id, and stay as 0.10.0
left them.

## Sweeps, after the rewrite

- My sweep: numbers of 9 countries (some glued to "tel:", "No.", "x", "Bed", "ab"), UUIDs with and without dashes,
  call ids, ids with a date, numbers and words. 6,000 texts under 10 settings, two seeds, 60,000 runs; 3,079 changed.
  No phone number written in the text is left.
- The reviewer's three sweeps, rerun:
  - numbers joined to ids by `: `, `_`, `/`, ` (`, ` `, `, ` and `-` (about 20,000 texts): no leak;
  - mixed texts: no phone left;
  - 30,000 texts: 2 give back digits outside an id, and both are dates right after a UUID ("…a8f0 (2026-12-29",
    "…7d08.2026-12-29").
- order-agent's 14,530 saved texts with a digit: unchanged with no country, PK and US. Its 17 hex ids are 32 digits
  with no dashes, which stay as 0.10.0 left them: over-redacted, not leaked.
- The call id that started this, `call-729e9f94-…-7bc37f49b098-20261223-174135`, no longer warns.
- No change to schema, evaluation or regression.

## Tests

New tests in `tests/test_redact.py`:
- a UUID kept in a text (with and without a country), and in the call id;
- a call id holding a number after a UUID: still warned about;
- numbers after letters that are no id, still replaced: "tel:", "No.", "Bed", a short hex word, after a dash, a
  non-hexadecimal letter;
- a number right after a UUID, still replaced;
- each of the review's leaks, as 0.10.0 gave it or with only the UUID's digits back;
- 32 digits with no dashes, and a UUID with more hexadecimal digits glued to it, or at the end of a longer chain: as
  0.10.0.

Mutations caught: no ids, the part outside the id dropped, dates kept replaced, no bracket, no call-id mask, a looser
block of 16, no letter, dash or end boundary.
