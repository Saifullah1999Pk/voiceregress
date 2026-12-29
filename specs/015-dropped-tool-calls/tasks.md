# Tasks: A tool call Pipecat dropped is not a pass

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 Tests in `tests/test_pipecat_driver.py` (fail first): a real OpenAI service with invalid arguments: the call
  is seen and `tool_not_called` fails; valid ones seen once; non-object arguments kept; two calls in one chunk;
  SambaNova's empty arguments; the stream still opened and closed; two replays at once (FR-001 to FR-003; the first
  build's "could not run" tests replaced after the review)
- [x] T002 `adapters/pipecat/transcript.py`: the model's stream read for tool calls (a log watcher first; replaced after the review); full suite,
  ruff, mypy
- [x] T003 README (FR-005); `specs/README.md` row 15; `research.md`
- [x] T004 Independent review; fixes test-first
- [ ] T005 PR, CI, merge; notes
