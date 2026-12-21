# Implementation Plan: One real failure, end to end

**Goal:** turn call 20261218-154424 into an approved test that fails on order-agent today and passes after a fix.
**Architecture:** a pydantic schema at the centre; store, evaluation and regression depend only on it; LiveKit is an
adapter; the command line connects them.
**Tech stack:** Python 3.12+, pydantic 2, PyYAML, uv, ruff, strict mypy, pytest. Extra: `livekit-agents` 1.9.
**Spec:** `specs/001-first-failure/spec.md`. **Constitution check:** passes, no exceptions.

## Files and interfaces

| File | Holds |
| --- | --- |
| `schema/base.py` | `SchemaError`, `Model` (keeps unknown fields), `parse(model, data)`, `unknown_fields(model)` |
| `schema/calls.py` | `CallRecord`, `TurnEvent`, `ToolCallEvent`, `ToolResultEvent`, `Source`, `AudioRef`, `Outcome` |
| `schema/cases.py` | `TestCase`, `Turn`, `ToolCall`, `ToolResult`, `Expectation` kinds, `Approval`, `content_hash(case)` |
| `schema/contracts.py` | `Finding`, `Observation`, `CallSource`, `CallRecorder`, `CallStore`, `Rule`, `ReplayDriver` |
| `store/files.py` | `JsonCallSource`, `FileCallStore(folder)`, `load_case(path)`, `save_case(path, case)` |
| `evaluation/numbers.py` | `said_numbers(text, unit=None) -> set[Decimal]` |
| `evaluation/rules.py` | `ArgumentSaid(tool, argument, unit)`, `build_rule(config)` |
| `evaluation/checks.py` | `judge(case, observation) -> list[str]` (the reasons it failed; empty means passed) |
| `regression/draft.py` | `draft(call, finding) -> TestCase`, `recorded_response(call, case) -> Observation` |
| `regression/approval.py` | `verify(call, case) -> list[str]`, `approve(call, case, by, at) -> TestCase`, `is_approved(case)` |
| `regression/run.py` | `run_case(case, driver, target, repeat, interval, retries) -> CaseResult`, `exit_code(results)` |
| `adapters/livekit/transcript.py` | `TranscriptDriver(timeout)`; a target returns a LiveKit `Agent` with an `llm` |
| `cli/config.py`, `cli/main.py` | `voiceregress.yaml`; `import`, `check`, `draft`, `verify`, `approve`, `run` |

`target` is `package.module:function`, called as `function(agent_inputs: dict, started_at: datetime) -> Agent`.

## Review focus

1. "forty minutes", "half an hour", "1,750", "40-40 minutes": read as numbers, no false finding.
2. A tool argument that is missing, null, or not a number: no crash, no finding.
3. Two caller lines in a row before the failure: all of them are played, in order, as separate lines.
4. A call id that is not a safe file name (`../x`): refused, nothing written.
5. Non-English or curly-quote text in a test file on Windows: saved and hashed the same everywhere (UTF-8).
