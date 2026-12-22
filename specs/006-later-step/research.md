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
