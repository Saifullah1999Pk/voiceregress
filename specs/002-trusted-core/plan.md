# Implementation Plan: A core others can trust

**Goal:** three more kinds of rule and redaction on import, proved on a second real failure.
**Architecture:** the rules stay plain functions over a call record. A finding carries the expectation its test will
have, so `draft`, `verify` and `run` need no knowledge of rules. Redaction runs between reading and storing a call.
**Spec:** `specs/002-trusted-core/spec.md`. **Constitution check:** passes, no exceptions.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/cases.py` | `Pattern` (a checked regular expression), `NotSaidCheck(pattern)` |
| `evaluation/phrases.py` | `says(pattern, text) -> bool` |
| `evaluation/rules.py` | `RequiredFirst(tool, said, tools)`, `NeverSay(pattern)`, `AskedAgain(question, answer, answered_by)` |
| `evaluation/checks.py` | judging `not_said` |
| `store/redact.py` | `redact(call, phones=True, patterns={}) -> tuple[CallRecord, dict[str, int]]` |
| `cli/config.py`, `cli/main.py` | the `redact` section; `import` applies and reports it |

`required_first` drafts the existing check `tool_not_called`: at that moment the tool must not be called at all.
`not_said` is a new kind of check; ADR-07 says why the schema version stays 1.

## Review focus

1. Prices read out in a row ("1450 650 250") must not become a phone number.
2. A label must not add a number to a line: `[phone-A]`, not `[phone-1]`, or `argument_said` would hear a 1.
3. A pattern that matches the empty string would flag every line: refused.
4. The same number written "0300-1234567" and "zero three zero zero..." gets one label.
5. A phone number inside the call id cannot be replaced: the user is warned.
