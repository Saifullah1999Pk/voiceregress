# Tasks: A tool call AWS Bedrock dropped is not a pass

**Spec:** `spec.md` | **Plan:** `plan.md`. Test-first: each test is seen failing before the code it needs.

- [x] T001 `pipecat-ai[aws]` in the dev group; tests (fail first): an invalid and a valid Bedrock call both seen and
  `tool_not_called` fails; one call once; the placeholder tool's reply gives no calls (FR-001, FR-002)
- [x] T002 `adapters/pipecat/transcript.py`: the Bedrock noter and wrapper; full suite, ruff, mypy
- [x] T003 README (FR-004); `specs/README.md` row 18; `research.md`
- [x] T004 Independent review; fixes test-first
- [ ] T005 PR, CI, merge; notes
