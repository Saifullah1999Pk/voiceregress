# Tasks: Tested on every supported version, and on random inputs

**Input**: `specs/034-test-matrix/` (spec.md, plan.md). Each randomised check is shown to fail with its property
broken on purpose (constitution VI).

## Phase 1: Setup

- [x] T001 Add `hypothesis` to the dev group in `pyproject.toml`; `uv lock`.

## Phase 2: User Story 1 - It works on the version a user has (P1)

**Independent test**: the suite passes on Pipecat 1.17.0 + LiveKit 1.9.0, and on the newest in range.

- [x] T002 [US1] `tests/test_audio_driver.py`: assert `final_response_timeout` only where LiveKit's
  `APIConnectOptions` has the field; run the suite on the oldest versions (all pass).
- [x] T003 [US1] `.github/workflows/ci.yml`: jobs `oldest` (3.12, the versions pinned over the lock, `uv run
  --no-sync`) and `newest` (3.13, `--upgrade` within the ranges, `continue-on-error: true`); both print the versions.

## Phase 3: User Story 2 - Redaction and the schema on inputs nobody wrote (P1)

**Independent test**: `tests/test_properties.py` passes; each check fails when its property is broken on purpose.

- [x] T004 [P] [US2] `tests/test_properties.py`: phone numbers (valid, several regions, varied digits; national,
  international, E.164 and spaced/dashed/dotted writings) in generated text with no other digits: redacted with the
  region, no digit is left; redacting twice changes nothing; two writings of one number share one label.
- [x] T005 [P] [US2] `tests/test_properties.py`: generated call records and transcript test cases round-trip
  (`parse`/`model_dump`; the test case also through `save_case`/`load_case`).
- [x] T006 [US2] Break each property on purpose (a mutant of the code it checks) and see its check fail; fix any real
  problem found, with a test of its own.

## Phase 4: Polish

- [ ] T007 `specs/README.md` row; the full suite; push; CI (the new jobs green); review; fixes; PR; merge.

## Dependencies

T001 before T004-T006. T002 before T003. T004 and T005 in parallel. T007 last.
