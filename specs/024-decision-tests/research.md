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
  both lines, so replaying one is another question).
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

A run on the real agent is measured below (2026-12-30, after the release of 0.15.0).

An older release refuses the mode: 0.14.0, installed from its tag, ran an approved `audio_then_agent` test as "could
not run" ("mode: Input should be 'transcript' or 'audio'") and exited 2.

## Independent review

0 critical, 2 important, 8 minor; all fixed test-first:
- **Important: a hearing failure approved a decision test.** `verify` passed a test whose agent check passed on the
  call because its `heard_number` failed. Now the agent's step must fail on the call.
- **Important: `--then N` could not draft the main case.** The rules judge the call as heard, so an agent that
  confirmed the 1750 it misheard broke no rule and there was no finding to name. `--then` is now a flag: the rules
  run on the call with the line as said (`as_said`), and every problem in the first step after the line is a check.
  On the fixture call, `argument_said total` finds nothing as heard and the 1750 with the line as "1,450".
- Minor: an agent error now says what was heard; the model shown is the recogniser's then the agent's; one test
  file per line (`-then`), so two findings no longer clash; `--then` messages and help name the mode; a note of the
  agent's code before its answer, a line it never answered, and a tool's result after the line are refused; a test
  pins `verify` judging the agent's words; README notes that the mode needs the caller's audio.
- Kept: the schema message now reads "an audio test" (was "a audio test"), a grammar fix no test pinned.

## Re-review of the fixes

0 critical, 1 important, 4 minor:
- **Important: `asked_again` on the line as said made asking again a failure.** With the line corrected to "tikka",
  an agent that asked again after hearing "pickup" broke `asked_again`, so the draft held `not_said` and a run
  where the agent asked again failed. Now only `argument_said` rules see the line as said; the others see the call
  as it went (`follow_findings`).
- `verify` judges the agent's step on its own (`judge_decision`): a call that heard an empty line no longer made a
  test useful through "the recogniser heard nothing".
- A tool's result right after the line is refused as late, not as "did not answer". A tool call before the line with
  no result at all was refused too, until the final check: that blocked LiveKit records that replay right (LiveKit
  leaves such a call out, on the call and in the replay), and plain `draft` accepts the same history.
- Known limit, kept: `argument_said` reports each number once per call, so if the agent had already used the number
  unprompted before the line, the first step after it has no finding and `--then` refuses. Write that test's check
  by hand.
- Kept: the model shown is the recogniser's alone when the agent did not run (it gave nothing).

42 mutations of the new code in all, each caught by a test.

Final check of these fixes: 0 critical, 0 important, 2 minor (the unanswered-call refusal above, removed; `verify` of
an empty line now also says why the agent's step failed).

## On the real agent

Measured 2026-12-30 with 0.15.0 on order-agent's LiveKit replay target (the job's real prompt and tools, Gemini
`gemini-3.5-flash-lite`) and its recogniser (Deepgram `nova-3` through LiveKit's gateway), on Saif's approved
18 December clip: the restaurant saying "the chicken tikka was for 600 rupees", event 16. The chain ran one at a
time, 8 s apart; the same step was replayed with the true line as a transcript test. Six runs of each:

| The agent was given | Asked for the total, no tool | `set_price` chicken karahi 1450 | `set_price` chicken tikka 600 |
| --- | --- | --- | --- |
| What Deepgram heard ("chicken pickup", 6 of 6) | 5 | 0 | 1 |
| The true line | 1 | 4 | 1 |

On the call itself the agent heard "pickup" and set the karahi's price. What Deepgram heard reached the model every
time, and the mishearing changes the agent's step: after "pickup" it mostly moves on without a price, after the true
line it mostly records one. The model is not steady on this line, so a test of it needs `--repeat`. No rule of the
project flags this step, so `--then` drafts nothing here; a check would be written by hand.
