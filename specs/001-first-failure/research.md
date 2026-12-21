# Research: can the first failure be replayed?

Measured on 2026-12-21, before any package code was written, with a throwaway script. Each request replays the
recorded conversation up to the failure and looks at the agent's next response. Both of order-agent's models were
used: `gemini-3.5-flash-lite` and `gemini-2.5-flash`. Provider errors are left out of the counts.

## R1. Call 20261217-123240 does not replay

The agent confirmed 2,500 after the restaurant had corrected its total to 2,600.

| Conversation replayed | Confirmed 2,500 |
| --- | --- |
| As saved | 0 of 18 |
| With cut-off tool calls added before "2600 rupees" | 0 of 12 |
| With cut-off tool calls added after "2600 rupees" | 0 of 20 |
| Without the final "2600 rupees" | 5 of 12 |

The server log shows the reply was requested as "2600 rupees" arrived, and that an earlier reply was cut off at that
moment. The agent behaved as if it had not heard the correction. The saved report cannot show why: it leaves out tool
calls the caller cut off, and it does not hold what the model was sent. **The cause is not known.** No test is built
on this call.

## R2. Call 20261218-154424 replays

The restaurant gave a total and no delivery time. The agent called `confirm_order` with `delivery_minutes: 45`.
Replayed: **45 again in 19 of 19 runs**. The same mistake is in call 20261206-191808, on an older version.

order-agent's own rules refused the call both times, so no wrong order was placed. The cost was an extra turn.

## Decisions

- Call 20261218-154424 is the first failure to convert.
- A call record has a `gaps` list, where an importer says what it knows is missing.
- A recorder (later milestone) must save cut-off tool calls and what the model was sent.
- Reproducing the failure is measured before a test is trusted: `run --repeat`.
