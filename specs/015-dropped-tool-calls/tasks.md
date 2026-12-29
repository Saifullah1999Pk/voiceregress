# Tasks: A tool call Pipecat dropped is not a pass

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests in `tests/test_pipecat_driver.py` (fail first): a real OpenAI service with invalid arguments is
  "could not run" with the reason; with valid ones the call is seen; AWS Bedrock's message; two replays at once; no
  sink left after a run (FR-001 to FR-003)
- [x] T002 `adapters/pipecat/transcript.py`: the model's stream read for tool calls (a log watcher first; replaced after the review); full suite,
  ruff, mypy
- [x] T003 README (FR-005); `specs/README.md` row 15; `research.md`
- [x] T004 Independent review; fixes test-first
- [ ] T005 PR, CI, merge; notes
