# Implementation Plan: Phone numbers in every digit script

**Architecture:** `store/redact.py` reads a text through `_PLAIN`, a table that turns one character into one other, so a
match in the plain text has the same place in the original. Today it maps dashes and slashes, and the digits of three
scripts. It will map every character whose Unicode category is a decimal digit (`Nd`, 680 characters in 68 scripts) to
its ASCII digit, built from `unicodedata` on first use. Everything after (patterns, cutting, numbering plans, labels, the
call-id warning) already works on the plain text, so it needs no change. **Spec:** `specs/013-every-digit-script/spec.md`.
**Constitution check:** passes. Store only, no new dependency (II); privacy by default, only ever adds (VII);
test-first (VI); claims from counted sweeps (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `_PLAIN`: dashes and slashes as today, and every `Nd` character to its ASCII digit |
| `tests/test_redact.py` | a number in each of the 68 scripts, without and with a country; one label with its ASCII form; amounts and times stay; mixed scripts; digits that are not decimal stay; the call-id warning |
| `README.md` | "Personal data": numbers in any digit script |
| `specs/013-every-digit-script/research.md` | the hole, the sweeps (SC-001 to SC-004), the review |

## Review focus

1. A character that `unicodedata` calls a digit but is not `Nd` (superscripts, circled digits): must stay as it is.
2. Places: the table must map one character to one, or every later replacement is off.
3. Speed of building and using a larger table.
4. A digit outside the Basic Multilingual Plane.
5. Labels: the same number in two scripts.
