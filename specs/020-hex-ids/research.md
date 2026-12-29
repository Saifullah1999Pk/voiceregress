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

## Design

A match of 0.2.0's patterns that starts right after a letter a-f, inside a run of hexadecimal characters and dashes
holding at least 16 of them, loses its part inside that run. The search goes on from the run's end.

The first build dropped the whole match. Its sweep found that this left real numbers. A number written right after an
id ("…3fc3c2f073 (11) 2345-6786", "…dbed91a07 0121 234 5679") was taken by 0.10.0 because the match began in the id
and ran on into it. So the part of the match after the id stays taken, and only the digits inside the id are given
back. This is the second stated exception to "only ever adds".

## Sweeps

- Random texts: numbers of 9 countries (at home, with `+`, E.164; some glued to "tel:", "No.", "x", "Bed", "ab"),
  UUIDs with and without dashes, call ids, ids with a date, numbers and words. 6,000 texts under 10 settings, two
  seeds, 60,000 runs; 3,380 changed. Every digit given back lies inside a run of 16 or more hexadecimal characters,
  and no phone number written in the text is left. The first build left 96.
- order-agent's 14,530 saved texts with a digit: 13 change, with no country, PK and US. Each change only keeps an id
  whole.
- No change to schema, evaluation or regression.

## Tests

15 new tests in `tests/test_redact.py`:
- ids kept, in a text (with and without a country) and as a call id;
- numbers after letters that are no long id still replaced: "tel:", "No.", "Bed", a short hex word, after a dash, a
  non-hexadecimal letter;
- a number right after an id still replaced (three cases from the sweep).

Mutations caught: never in an id, short ids, no letter check, any letter, the part after the id dropped, the bracket
of the part after the id left out.
