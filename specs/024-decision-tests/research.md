# Research: Follow a mishearing into the agent's decision

Designed 2026-12-30, measured offline with fakes; no provider, key or local model was used.

## The gap

A transcript test starts from the words the call heard, so a mishearing is already its input. An audio test judges
the words and never runs the agent. On the 18 December call Deepgram heard "chicken tikka" as "chicken pickup"
(Milestone 4); no test could say what the agent did next, or notice when a new recogniser or prompt changed it.

## Design

- **A third mode, not new fields on an audio test.** An older release refuses an unknown mode when it reads the
  file, so the test can never pass there unjudged (ADR-07). Audio and transcript tests keep every rule they had.
- **The agent's step is judged against what the caller said.** Judged against what was heard, an agent that
  confirmed the misheard price would pass: it did what it was told. The caller meets the decision, so the decision
  is judged against `--said`. The fake-driver tests show both: 1750 heard and confirmed fails, 1450 passes, and an
  agent that asks again passes.
- **Each check on its own input** (ADR-08): hearing checks on what was heard, the others on the agent's step. A
  reason about the agent's step starts with what was heard, so a failure shows the chain.
- **Heard nothing fails, and the agent is not run**: it would answer an empty line, which says nothing about the
  call. A recogniser's or agent's error is could not run, prefixed with which one; errors are retried, as before.
- **One line, the first step.** The clip holds one caller line; the agent's reply to it is judged from its first
  step. `draft-audio --then` refuses a line the caller went on from before the agent answered (the agent answered
  both lines, so replaying one is another question), and a finding outside that first step.
- **Composition in the core.** `ThenAgentDriver` holds the project's audio driver with the recogniser target, and its
  transcript driver; `run_case` passes it the agent target. It imports no framework.

## Proof

- Unit tests with fake drivers: SC-001 and the run, retry and approval rules.
- CLI tests: `draft-audio --then` on the fixture call, `verify` failing on the call (the agent confirmed 45 minutes,
  which nobody said), `approve --listened`, `run` reporting the group apart, each side getting its own target.
- The real Pipecat and LiveKit drivers, chained as `run` chains them, with a fake recogniser that mishears and a fake
  model that says back its last line: the model got the misheard words, and `not_said` failed on them.
- 20 mutations of the new code, each caught by a test. One (the CLI swapping the two targets) first survived: the
  CLI fakes ignored their targets; a test now checks which target each side gets.

Not measured: a run on a real agent with a real recogniser. It needs a model and a recogniser (keys or local
models), so it waits for the project owner.

An older release refuses the mode: 0.14.0, installed from its tag, ran an approved `audio_then_agent` test as "could
not run" ("mode: Input should be 'transcript' or 'audio'") and exited 2.
