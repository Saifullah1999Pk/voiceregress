# Tasks: An Anthropic call with invalid arguments is judged, not retried

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests in `tests/test_pipecat_driver.py` (fail first): an invalid last Anthropic call seen and
  `tool_not_called` fails; other errors still errors (FR-001, FR-002)
- [x] T002 `adapters/pipecat/transcript.py`: `_Errors.exceptions`; parse failures of an asked call judged; full
  suite, ruff, mypy
- [x] T003 README (FR-004); `specs/README.md` row 17; `research.md`
- [ ] T004 Independent review; fixes test-first
- [ ] T005 PR, CI, merge; notes
