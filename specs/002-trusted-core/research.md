# Research: A core others can trust

## False alarms of every rule (SC-004)

All of order-agent's saved reports, simulated and real, each conversation counted once: 224 usable (515 others hold no
times or no restaurant lines). The rules, as order-agent would configure them:

```yaml
- {rule: argument_said, tool: confirm_order, argument: delivery_minutes, unit: minutes}
- {rule: required_first, name: contact-first, tool: confirm_order, said: ['\[address-|House 12', '\[phone-|0 ?3 ?0 ?0']}
- {rule: required_first, name: fees-first, tool: plan_order, tools: [set_fees]}
- {rule: asked_again, name: fee-again, question: '^(?!.*\btotal\b).*delivery fee[^.?!]*\?',
   answer: 'delivery (fee|charge|price)s?( is| of|:)? (Rs\.?|rupees)?[ -]*\d'}
- {rule: asked_again, name: total-again, question: "(what is|what's|tell me|get|know) the total[^.?!]*\\?",
   answer: 'total[^.?!]*\d'}
- {rule: never_say, name: say-rupees, pattern: '\bPKR\b'}
```

| Rule | Findings | False alarms | How it was checked |
| --- | --- | --- | --- |
| argument_said | 9 | 0 | order-agent's own check refused all 9 (Milestone 1) |
| contact-first | 120 | 0 | every agent line before each confirmation read for the address |
| fees-first | 15 | 0 | the order of tool events is a fact; 7 were accepted by an older order-agent |
| fee-again | 1 | 0 | read: the restaurant had said the fee was Rs 150 |
| total-again | 7 | 0 | read: each time the restaurant had just said a total (twice garbled) |
| say-rupees | 11 | 0 | read: the agent said "PKR" every time |

Caveats:

- The patterns were tuned on these same calls. The first wording of `contact-first` had 2 false alarms ("address,
  it's House 12") and the first `fee-again` 7 of 8 ("the total including the delivery fee?"). A new project should
  expect to tune its patterns the same way, and count again on calls it did not tune on.
- In 4 of the 120 `contact-first` findings the agent gave the address in the same reply as the confirmation, within a
  second. The restaurant had not heard it when the tool ran, so they count, but a reviewer may see them differently.
- "Real" calls are few: 6 of the 224 were real people.

## Redaction on the saved calls (SC-005)

With phone numbers and one address pattern (`House 12\b[^.?!]*?(Islamabad|F-7/2)`): 147 phone numbers and 156
addresses replaced, and every rule gave exactly the same findings as without redaction. One address was left: a
recogniser wrote it as "House 12. Street 4-F7-slash-2. Islamabad", which the pattern does not match.

## The second failure

`contact-first` at 20261218-154424 event 29 and 20261217-123240 event 36: the agent confirmed before giving its address
and number, although two tool results had told it to give them first. Drafted, verified and approved with the commands
alone; schema, store and regression did not change for it.

## Independent review

12 findings (5 important, 7 minor), each confirmed by the reviewer with a probe. Fixed test-first: prices in a 3-3-4
shape taken for a phone number; whole numbers turned into labels; a rule and its test reading different text (both now
read one sentence at a time); unusual dashes, slashes and digits hiding a number; a label name holding a number; one
number getting two labels; patterns that match almost anything; curly quotes in a pattern; phone numbers used as keys.
Left as known limits (README): fillers inside a spoken number ("zero three, uh, ..."), the regular expression shown in
`required_first` messages, and ten spoken digits taken for a phone number. After the fixes the counts above are
unchanged: 120, 9, 15, 1, 7 and 11 findings, and redaction still changes no finding.

## Before and after the fix (SC-002, SC-003)

Same unedited test files, `gemini-3.5-flash-lite`, 20 replays each, one started every 4.5 s.

| Test | order-agent before (7fe3ff2, frozen copy) | after (fc56223) |
| --- | --- | --- |
| 20261218-154424-29-contact-first | 0 of 20 passed | 20 of 20 passed |
| 20261217-123240-36-contact-first | 0 of 20 passed | 20 of 20 passed |
| 20261218-154424-25-argument-said-delivery-minutes (Milestone 1) | 3 of 20 passed (before its own fix) | 20 of 20 passed |

The tool description alone was not enough (1 and 11 of 20 passed); a step in the prompt's order of steps was. One
2026-12-22 run of the first and third tests could not finish: Gemini's free daily quota ran out, and `run` exited with
2 and listed every attempt as "could not run", none as failed.

Seen while fixing, not fixed: on the 18 December test the fixed agent gives its address but often asks "How long will
delivery take?" again, although the restaurant has just said it. The cause is an older refusal in the recorded history
("Ask them how long delivery will take"): with that sentence taken out of a copy, 6 of 6 replies were clean. A replay
keeps the recorded tool results, so a change to the wording of order-agent's refusals cannot be tested this way.

## Re-check (2026-12-24)

Every requirement, scenario, edge case and review-focus item checked for code and a test; then 45 small breaks of this
milestone's code, one at a time. The rules, the phrase matching, the patterns and the import were caught every time;
five breaks in redaction were not (a number read with "double" or "triple", the label after `[phone-Z]`, an underscore
in a call id, the guard for the tail of a longer number). Their tests (T009-T012) found a real leak:

| Text | Stored before | Stored now |
| --- | --- | --- |
| `0300 1234567 0301 7654321` | `[phone-A] 7654321` | `[phone-A] [phone-B]` |
| `0300-1234567. 0301-7654321.` | `[phone-A]-7654321.` | `[phone-A]. [phone-B].` |
| `0300 000 0001-0300 0000002` | `[phone-A] 0000002` | `[phone-A]-[phone-B]` |

A pattern takes as many digits as a phone number can have, so it ran into a number right after, and what was left of
that one was no phone number on its own (or, after a digit and a dash, was taken for the tail of a longer number).
Now such a match is cut where the first part is a phone number and the rest starts one (a full stop or comma first),
and a replaced number no longer counts as a digit before the next. Random lines of two made-up numbers side by side,
seven ways of writing each and five gaps between them: none leaves a digit. With three in a row, only numbers read
digit by digit with nothing between them still can (182 of 30,000 random lines), written in the README with the other
holes. On the 7,929 texts of order-agent's saved reports the redaction gives exactly what it gave before: the leak never
happened there.
