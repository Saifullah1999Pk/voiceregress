# Implementation Plan: Names and addresses the agent captured

**Architecture:** `store/redact.py`. `Redaction.arguments` (added to `ARGUMENTS` unless `default_arguments` is
false). `redact()` collects the values from the call's tool-call events before cleaning, and `_Labels` replaces them
last in every string it cleans, after the patterns and phones, never cutting a label: per value one pattern as written
and one as the patterns and phones leave it (its words joined by any other characters, word-bounded with the marks
that complete letters, case-insensitive), longest first, then the words of `name` values; each match takes the
value's label (`_label(kind, value key)`).
**Spec:** `specs/030-names-from-arguments/spec.md`. **Constitution check:** passes; privacy (VII) gains; the core
imports nothing new; test-first.

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `Redaction.arguments`; `_captured(call, arguments) -> list[(kind, value)]`; `_Labels` replaces them |
| `cli/config.py` | nothing new (the `redact` section is `Redaction`) |
| `README.md` | Personal data; the "not yet" list |

## Review focus

1. What a value matches: inside a longer word, across punctuation, a label already in the text, regex characters in
   a value, a one-letter word.
2. Labels: one per value across writings; two values sharing a word; the order against patterns and phones.
3. What stays: thought signatures and other kept fields; numbers; argument names (dict keys).
4. Tests drafted from such a call still verify.
