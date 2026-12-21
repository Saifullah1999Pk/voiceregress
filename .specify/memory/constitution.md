# voiceregress Constitution

## Core Principles

### I. One capability
The product converts a real production voice-agent failure into a reusable regression test. Work that does not serve
that path is deferred: dashboards, semantic search, analytics, provider benchmarks.

### II. The core knows no framework and no agent
`schema`, `store`, `evaluation` and `regression` MUST NOT import a voice framework, an LLM SDK or any agent under
test. Frameworks live in `adapters`. No business words (prices, orders, restaurants) appear in the core. A test
enforces the import rules.

### III. Deterministic first
Finding, drafting, verifying and judging use plain code: same input, same answer, no network, no clock. An LLM judge
may only ever be an optional extension.

### IV. A test earns its place
A draft MUST fail on the original call before it can be approved. A person approves it. An approval covers exactly
the content that was approved.

### V. Failure is not error
A wrong answer from the agent and a run that could not happen are different results, with different exit codes.
Nothing is guessed: a record that is missing something says so.

### VI. Test first
Every change starts with a failing test. Unit tests use no network. Claims about a real agent come from counted runs.

### VII. Safe by default
Replays never run the agent's real tools. Audio, keys and personal data never enter the repository.

## Governance
This file supersedes other practices here. Changing it takes a pull request with the reason.

**Version**: 1.0.0 | **Ratified**: 2026-12-21
