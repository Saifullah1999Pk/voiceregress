# Implementation Plan: Home numbers written without their trunk prefix

**Architecture:** one rule in `store/redact.py`, `_as_its_country_writes`. It reads a run's part as a number of the
country and accepts it when its figures are those of the national format (trunk prefix included), or those of the
country code and the number. Added: when the part is all of its run (`alone`), its figures are the national
significant number, and that differs from the national format's figures (the country has a trunk prefix), it is
accepted if grouped as the international format groups the number after the code, or written as one block. Labels
need no change: `_keys` already reads such a part with the region (Milestone 12). **Spec:**
`specs/014-no-trunk-prefix/spec.md`. **Constitution check:** passes. Store only (II); privacy by default, only ever
adds (VII); test-first (VI); the cost is measured and written down (VI).

## Files and interfaces

| File | Holds |
| --- | --- |
| `store/redact.py` | `_as_its_country_writes`: the national significant number, alone in its run, grouped internationally or in one block |
| `tests/test_redact.py` | IN, PK, GB, NG, TR without the 0, grouped and in one block; one label with the `+` and home forms; lists of amounts in `IN` not carved; next to other digits left; odd grouping left; no country unchanged |
| `README.md` | "Personal data": numbers written without their 0; ids and pairs of amounts shaped like one are replaced too |
| `specs/014-no-trunk-prefix/research.md` | the hole, the prototypes, the sweeps, the cost, the review |

## Review focus

1. Lists and quantities: anything carved out of a longer run.
2. Countries with odd trunk prefixes (Hungary's "06", Argentina's "15", Brazil's carrier codes, Russia's "8").
3. Spoken digits ("nine eight seven..."), which have no grouping to see.
4. Add-only against `main`.
5. Labels: the same number with and without its 0, and with `+`.
