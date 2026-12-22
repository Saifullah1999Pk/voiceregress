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
