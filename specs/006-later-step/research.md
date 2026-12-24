# Research: Replay a later step of a reply

## How many findings a later step holds (SC-001)

order-agent's saved reports, each conversation once (224 usable), the rules of `first-voice-test/voiceregress.yaml`,
tool results added as events after their calls (scratchpad `m6/later.py`).

| Rule | Findings | Refused before | Refused after | Later step, drafted and verified |
| --- | --- | --- | --- | --- |
| argument_said | 9 | 1 | 0 | 1 |
| contact-first | 120 | 13 | 0 | 13 |
| fees-first | 15 | 1 | 0 | 1 |
| fee-again | 1 | 0 | 0 | 0 |
| say-rupees | 11 | 1 | 0 | 1 |
| total-again | 7 | 4 | 0 | 4 |
| all | 163 | 20 | 0 | 20 |

Every one of the 163 drafts fails on its own recorded call (`verify`), so each could be approved.

## The proof call (SC-002)

The call is **20261216-151449**, a browser call of 16 December (Saif as the restaurant, Bundu
Khan): the restaurant said "the total is 1,850 rupees" (event 15); the agent called `plan_order`, `set_price`,
`add_item`, and after their results asked "Could I get the total and delivery time, please?" (event 22,
`total-again`). Exported with `export_call.py --choice bundu_khan --timezone Asia/Karachi --agent-version 881e04a`
(the last commit before the call, local reflog), imported, drafted (finding 2), verified: it fails on the recorded call.
Approved in a scratch copy only, as a measurement.

The agent of its time: a worktree of 881e04a with today's `replay_target.build` copied in (that commit has every part it
uses: the job's prompt and tools; today's model setting). Today's agent: `feat/voiceregress` 86a24a7.

First run on 881e04a, 10 replays: all could not run. 7 were Gemini's free daily quota (used up by Milestone 5's runs).
3 were a real gap, now fixed: **Gemini 3 refuses a function call of the current turn that has no thought signature**
(400 "Function call is missing a thought_signature"), and a later-step test puts the agent's own calls after the last
caller line with none kept. Pipecat's Gemini adapter already sends Google's placeholder `skip_thought_signature_validator`
on unsigned calls (1.17 and 1.19); LiveKit's Google plugin sends only the signatures it keeps by call id, so the LiveKit
driver adds the placeholder there for the calls in `already_done` (earlier turns are sent as before). Checked offline on
LiveKit's real Google plugin: the three calls go out with the placeholder.

## Independent review

2 important, 4 minor, each confirmed with a probe (scratchpad `review006/`). Fixed test-first:

| Finding | Fix |
| --- | --- |
| Pipecat recordings do not keep a reply's step order (parallel calls as separate messages; words after the calls), so later steps were drafted from things that never happened | `CallRecord.steps_in_order` (false for Pipecat folders); `draft` refuses a later step from such a record; README limit |
| 0.1.0 keeps `already_done` as an unknown field, the hash still matches, and it replays the first step | from 0.2 a test with an unknown field is neither approved nor run (ADR-01, ADR-09); version 0.2.0; README |
| LiveKit context split parallel calls into separate steps | consecutive calls share a `group_id` |
| The signature workaround relies on a private store and can fail quietly | documented in ADR-09: it can only make a test not run, never pass wrongly |
| `already_done` accepted a result before its call, and two results | refused |
| `argument_said` took a number from a tool's result as invented | `from_tools: true` counts tool results as given; off by default (counting them always hid the clinic's Milestone 5 failure, found in Milestone 7) |

After the fixes: the 224 conversations give the same 163 findings, all drafted and verified; the ten tests on disk keep
their hashes; 343 tests pass.

## The proof, measured (SC-002: not met)

Gemini's quota was back the same evening. One replay on today's agent passed with the replayed turn's calls signed, so
the placeholder works against the live API. Then, 10 replays each, `--interval 4.5`:

| Call | Agent | Model | Passed |
| --- | --- | --- | --- |
| 20261216-151449 event 22 | 881e04a (the call's code) | gemini-3.5-flash-lite (first of the hedged pair) | 10/10 |
| 20261216-151449 event 22 | 881e04a | gemini-2.5-flash (the pair's other model) | 10/10 |
| 20261213-161545 event 17 (`happy_path` eval, Pipecat head) | 1bebd72 (the run's code), scratch target for its fixed-list brief | gemini-3.5-flash-lite | 10/10 |

Neither failure comes back, so neither test can be trusted (ADR-06), and today's agent was not measured on them. What
the replays say:

- 16 Dec: exactly the line `add_item` told it to say ("I'd like one half chicken karahi for delivery, please."). On the
  call the agent spoke 19 s after the result. order-agent (881e04a) sends a developer message when a turn comes back
  empty ("You said nothing. Continue the call: ..."), and neither the empty turn nor that message is in its report.
  With both added (scratch probe, 5 runs) the agent also gave its address and number (2/5), as on the call, but never
  asked for the total.
- 13 Dec: the address and number, as on the call, but never "the total again?". Replayed as a first step instead (the
  words in the same response as the calls), it called `set_fees` and said nothing (3/3).

So the reports do not hold everything the model saw: empty turns, nudges, and on the Pipecat head the step structure.
This is the Milestone 1 lesson again (a record's gaps decide whether a failure replays). What follows:

- The recording reader now names, as a gap, messages the agent's own code added mid-call (developer or system); it
  used to drop them silently. A test cannot hold them yet.
- A proof needs a call recorded by the LiveKit recorder (Milestone 3's T005, Saif's live calls), whose items are the
  model's own context.

## Afterwards

- Milestone 7 gave a test a step for those messages (notes), and found the likely reason neither failure came back:
  Gemini 3's thought signatures, which neither report holds. Replayed with a call's own signatures, a failure came
  back 10 of 10 times; without them 0 of 10 (`specs/007-code-notes/research.md`). These two calls were not measured
  again: their reports cannot give the signatures back.
- Milestone 3's live calls were made on 2026-12-23 by a script in place of a person (`specs/003-livekit-recorder/`).
  Neither of them made a later-step failure, so SC-002 stays not met until a recorded call does.

## Re-check (2026-12-24, base e3f2ed4)

Spec Kit's converge step, by hand: 37 small breaks (33 caught) and an independent review that read the replays
against LiveKit Agents 1.9.6.

| Found | Effect | Now (task) |
| --- | --- | --- |
| The replay sent every tool result with `is_error=False`; the record folded a raise and a refusal into `ok=false` | the step after a crashed tool, which a later-step test judges, saw an answer where the model on the call saw an error (Gemini: `{"error": ...}`) | `raised`, an optional field, from the recording to `is_error` (T006) |
| The agent's words had their own id and its calls a group of their own | an OpenAI-style model got two assistant messages where the call had one (Gemini merges them, so order-agent was not affected) | the words take the calls' group as their id (T007) |
| `verify` judged the call's step, whatever `already_done` the test held | a test with `already_done` taken out verified, then judged the first step, which never failed | refused unless `already_done` lists the call's steps (kinds and ids) (T008) |
| Two results for one call in a record reached the schema in `draft` | a traceback instead of a reason | refused by `draft`; two calls with one id by the schema (T009) |

Afterwards: the 3 survivors that were behaviour without a test and 10 of the fixes' own breaks: all caught but two
that change nothing (the same expression written another way; a group the first call gives itself the same name).

Not confirmed, left as it is: the review thought parallel calls might reach the model in the order they finished on the
call but in the order they were made in the replay. The record sorts results by the time each was made, and calls by
theirs, which should be the order LiveKit puts them in its context; no recording with results out of order was at hand to
check it.
