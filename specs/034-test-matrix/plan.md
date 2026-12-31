# Implementation Plan: Tested on every supported version, and on random inputs

**Branch**: `034-test-matrix` | **Date**: 2026-12-31 | **Spec**: `specs/034-test-matrix/spec.md`

**Architecture:** two independent parts, no change to the package itself.
(A) `.github/workflows/ci.yml` gains two jobs beside the locked matrix: `oldest` (Python 3.12) syncs the lock, then
installs `pipecat-ai[google,anthropic,aws]==1.17.0` and `livekit-agents==1.9.0` over it and runs the suite with
`uv run --no-sync` (a plain `uv run` would sync the lock back); `newest` (Python 3.13) does the same with
`--upgrade` within the declared ranges (`>=1.17,<2`, `>=1.9,<2`) and `continue-on-error: true`, printing the
versions it ran on. The one test the oldest run fails (`tests/test_audio_driver.py`, LiveKit's
`final_response_timeout`, absent before 1.9.1) asserts it only where LiveKit has it, as the driver already does.
(B) `hypothesis` joins the dev dependencies; `tests/test_properties.py` holds the randomised checks: phone numbers
from `phonenumbers`' own valid examples for several regions, varied in their digits and kept only when still valid,
written in its national, international and E.164 forms and with spaces, dashes or dots, inside generated text with no
other digits; redaction with the number's region leaves no digit, is idempotent, and gives two writings of one number
one label. Generated call records (turns, tool calls and results with increasing seq and matching ids) and transcript
test cases round-trip through `parse` and `model_dump`, and the test case through `save_case`/`load_case`.
**Constitution check:** passes. II: nothing in the core changes. VI: test-first holds (the checks are the work; each
is shown to fail with its property broken on purpose). VII: nothing leaves the machine; no runtime dependency.

## Technical Context

Python 3.12 and 3.13, uv, pytest; Hypothesis (dev only, free). Measured 2026-12-31 before planning: the suite on
Pipecat 1.17.0 + LiveKit 1.9.0: 1 failed (the test above), 1434 passed; on the newest in range (Pipecat 1.19.0,
LiveKit 1.9.7): 1436 passed, 1 skipped, 2 xfailed (after the fix to that test).

## What the checks found (T006)

- A test case line holding U+0085 ("next line") was read back from its file as a space: PyYAML writes it inside
  single quotes, where it folds. `save_case` now writes such a text double-quoted (`\N`); its own test is in
  `tests/test_store.py`.
- A too-broad `not_said` pattern ("X") was refused saying it "matches every line"; it matches "x". The message now
  says what it matched (a test of its own).
- Each check fails with its property broken on purpose: a replacement one character short (digits left), the
  redactor reading its own labels as numbers (a second pass changes the text), keys of every digit as written (two
  writings, two labels), a field the save leaves out, and the next-line fix taken out. Mutants of one redaction layer
  alone (the patterns, or the country's numbering plan) changed nothing: either layer catches every writing generated.

## Files and interfaces

| File | Holds |
| --- | --- |
| `.github/workflows/ci.yml` | jobs `oldest` and `newest` |
| `tests/test_audio_driver.py` | the `final_response_timeout` assertion only where LiveKit has the option |
| `pyproject.toml`, `uv.lock` | `hypothesis` in the dev group |
| `tests/test_properties.py` | the randomised checks (a few hundred cases each, no deadline) |
| `specs/README.md` | the row |

## Review focus

1. The extra jobs really run on the versions they name (no lock re-sync) and say which.
2. The generated numbers are valid and their writings are ones a call could hold; nothing generated is filtered so
   hard that the checks test little.
3. A found leak is fixed or, if a named trade-off, excluded with its reason; no check is loosened silently.
4. The randomised checks' run time stays small beside the suite's.
