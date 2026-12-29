# Implementation Plan: Digits inside a hexadecimal id are no phone number

**Architecture:** in `store/redact.py`, `_stretches`: 0.2.0's matches (`before`) come from `_outside_hex_ids`. A match
overlapping a UUID (`_HEX_ID`, exactly 8-4-4-4-12 hexadecimal digits standing alone) loses its digits inside it; its
parts outside stay (`_Part`, `_outside_part`), but a part that is only a date. `has_phone` masks UUIDs in a call id
first (the review rewrote the first design, a run of 16 hexadecimal characters, which let numbers go).
Everything after (region parts, labels, the call-id warning, both readings of Milestone 13) follows. **Spec:**
`specs/020-hex-ids/spec.md`. **Constitution check:** passes. Store only (II); privacy (VII): a second narrow,
stated exception to "only ever adds", measured; test-first (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `_HEX_RUN`, `_HEX_ID_SHORTEST = 16`, `_in_hex_id(plain, start)`; used for `before` in `_stretches` |
| `tests/test_redact.py` | an id in a text kept; the call id not warned about; numbers after a letter that is not in a hex id still replaced; a short hex-like word before a number still replaced |
| `README.md` | ids kept |
| `specs/020-hex-ids/research.md` | the sweeps, the review |

## Review focus

1. A real phone number given back: glued to letters a-f, inside a long token.
2. The region's parts: do any still take digits inside an id?
