# Implementation Plan: Redaction v2, phone numbers cut where they end

**Architecture:** all in `store/redact.py`. A broader pattern finds *runs*: groups of digits (figures or spoken
digits, "double"/"triple" included) joined by the separators a number is written with (space, dash, dot, brackets,
comma). Each run is cut into its written groups. With `redact.region` set, the groups are covered by a search over
the cuts between groups (never inside a group): a part is a valid number if libphonenumber (`phonenumbers`, pure
Python, Apache-2.0, offline) parses it as a valid number of the region, or of any country when it starts with `+` or
`00`. The cut that covers the most digits with valid parts wins (then fewer parts, then earlier). Valid parts get
labels; the text between and around them is given to today's `_PHONE` patterns, so digits no valid number covers are
judged exactly as today (FR-003). *Revised after the review:* the parts only refine 0.2.0's
matches (they must cover every digit 0.2.0 took up to the last part; only amounts after it are let go), a new number
needs its whole run, ties go to the earliest parts, and runs over 64 groups keep 0.2.0's answer. *Revised after the
second review:* the plan only adds to 0.2.0's matches (their union is replaced), so no digit 0.2.0 replaced can come
back; see research.md. Without a region only `+`/`00` parts are checked, the rest as today. Labels keep
using the last ten digits (FR-004). The configuration refuses a region libphonenumber does not know. **Spec:**
`specs/009-redaction-v2/spec.md`. **Constitution check:** passes. `phonenumbers` is neither a voice framework nor an
LLM SDK (II); same input, same output, no network (III); test first (VI); privacy by default, a doubt is replaced
(VII).

## Files and interfaces

| File | Holds |
| --- | --- |
| `pyproject.toml` | `phonenumbers>=8.13` in the core dependencies |
| `store/redact.py` | `Redaction.region: str \| None` (validated); `_RUN` (the run pattern); `_groups(run) -> list[Group(start, end, digits)]`; `_best_cut(groups, region) -> list[(first, last)]` (the valid parts); `_Labels._phones_out` uses them, then today's `_PHONE` on the rest |
| `tests/test_redact.py` | `KNOWN_HOLES` become passing tests with their region (one per case); the list of times a test that it stays replaced; region validation; no region = today |
| `README.md` | "Personal data": `region`, what it closes, what stays open |
| order-agent's configuration | `redact.region: PK` (its own repo, later) |

## Review focus

1. A run that is one valid number one way and two another ("0300 1234567 0301 7654321" vs a 15-digit reading).
2. Spoken digits back to back, with "double"/"triple" spanning a cut.
3. A valid part followed by an amount, a time or a date: the amount kept, nothing of the number left.
4. A foreign number without its country code in a project with a region: still replaced (today's patterns).
5. Speed on 7,929 texts; a pathological run (hundreds of digit groups) does not blow up.
