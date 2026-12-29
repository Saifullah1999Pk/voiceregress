# Tasks: Every tool call of an Anthropic reply

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 `pipecat-ai[anthropic]` in the dev group; tests in `tests/test_pipecat_driver.py` (fail first): two
  `tool_use` blocks both seen and `tool_not_called` fails; one block seen once (FR-001, FR-002)
- [x] T002 `adapters/pipecat/transcript.py`: the Anthropic noter, `_create_message_stream` wrapped; full suite, ruff,
  mypy
- [x] T003 README (FR-004); `specs/README.md` row 16; `research.md`
- [x] T004 Independent review; fixes test-first
- [ ] T005 PR, CI, merge; notes
