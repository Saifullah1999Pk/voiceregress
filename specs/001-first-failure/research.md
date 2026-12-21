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
| With cut-off tool calls added after "2600 rupees" | 0 of 30 |
| Without the final "2600 rupees" | 5 of 12 |

The server log shows the reply was requested as "2600 rupees" arrived, and that an earlier reply was cut off at that
moment. The agent behaved as if it had not heard the correction. The saved report cannot show why: it leaves out tool
calls the caller cut off, and it does not hold what the model was sent. **The cause is not known.** No test is built
on this call.

## R2. Call 20261218-154424 replays

The restaurant gave a total and no delivery time. The agent called `confirm_order` with `delivery_minutes: 45`.
Replayed: **45 again in 19 of 19 runs**. The same mistake is in call 20261206-191808, on an older version.

order-agent's own rules refused the call both times, so no wrong order was placed. The cost was an extra turn.

## R3. One extra argument in the history hides the failure

order-agent's report fills in `corrected: false` when the model left it out. With that argument shown in one earlier
tool call, the same unfixed agent invents a time far less often. Both requests were sent in turn, at the same time, to
the same two models (the made-up ids of the tool calls differed too):

| `set_fees` in the replayed conversation | Invented a delivery time |
| --- | --- |
| Without `corrected` | 13 of 19 |
| With `corrected: false` | 4 of 20 |

So a replay is only as good as its record: small additions change how often a failure comes back. The exporter now
leaves these flags out and lists that as a gap. A recorder must save what the model was sent, not a tidied copy.

## R4. False alarms of `argument_said`

Run on `confirm_order.delivery_minutes` over every saved order-agent call that holds the caller's lines and real tool
times: 224 calls (6 real), 212 confirmations. It flags 9, and order-agent's own, separately written rule had refused
the same 9 for the same reason. No false alarm. 519 older reports could not be used.

## Decisions

- Call 20261218-154424 is the first failure to convert.
- A call record has a `gaps` list, where an importer says what it knows is missing.
- A recorder (later milestone) must save cut-off tool calls and what the model was sent.
- Reproducing the failure is measured before a test is trusted: `run --repeat`.

## Results (2026-12-21)

One test file, unchanged between the two rows, run from a folder holding only the test and the configuration, on
`gemini-3.5-flash-lite`:

| order-agent | Passed | Invented a time |
| --- | --- | --- |
| Before the fix | 3 of 20 | 17 of 20 (45 minutes 12 times, 30 minutes 5 times) |
| After the fix | 20 of 20 | 0 of 20 |

- SC-001 to SC-006 are met.
- The first fix only told the model not to guess. It still failed 2 of 20 replays (measured with the weaker request of
  R3). The second lets the tool be called without a time, and order-agent then asks for it.
- In a smaller side test on the fixed agent, the weaker request of R3 still gave an invented time in 3 of 17 replays
  over the two models. The problem is much rarer, not proven gone. order-agent's own rule still refuses such a call.
