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
five breaks in redaction were not ("double" and "triple", the label after `[phone-Z]`, an underscore in a call id, the
guard for the tail of a longer number). Their tests found a leak:

| Text | Stored before | Stored now |
| --- | --- | --- |
| `0300 1234567 0301 7654321` | `[phone-A] 7654321` | `[phone-A] [phone-B]` |
| `0300-1234567. 0301-7654321.` | `[phone-A]-7654321.` | `[phone-A]. [phone-B].` |
| `0300 000 0001-0300 0000002` | `[phone-A] 0000002` | `[phone-A]-[phone-B]` |

A pattern takes as many digits as a phone number can have, so it ran into the number after it, and what was left of
that one was no phone number on its own. A first fix cut such a match where both sides were phone numbers; an
independent review showed it cut numbers read digit by digit in the middle (a new leak, and dates after them lost).
The redaction now follows five rules, each with its tests:

- a number is cut from the next only where a whole number (10 digits) comes before the gap;
- a number in figures ends at a full stop, and a dot sits inside one only between groups (0300.1234567);
- a number in figures that is whole before its last group, after a space, ends there ("0300 1234567 150 rupees");
- the next number may open with a bracket or a plus, or be in words, and may start right after the one replaced;
- "1,750" and "1.5" are no spoken digits.

Each condition was broken on purpose and the suite failed; conditions whose removal never changed a result on random
lines were taken out. Measured on 20,000 random lines of made-up numbers (seed 11; seeds 12 and 13 gave the same):

| Case | 0.2.0 | Now |
| --- | --- | --- |
| Two or three numbers in a row (nine writings, seven gaps): a digit of one left | 4,570 | 0 |
| A date, time, amount or price after a number, lost: after a full stop | 2,346 of 4,980 | 105 |
| ... after a comma | 326 of 4,984 | 119 |
| ... after a space | 2,377 of 5,011 | 114 |
| Three numbers read digit by digit in a row: a digit left | 182 of 30,000 (with the first fix) | 0 of 10,000 |

What is still lost after a number is a single digit right after one read digit by digit ("... six seven. 2 biryani"):
it cannot be told from the number's last digit; the README says so. On the 7,929 texts of order-agent's saved reports
the redaction gives exactly what 0.2.0 gave. A line of 200,000 characters of digits takes about 1 s (0.1 s in 0.2.0).

Also from the review: two rules of one kind with no names gave their findings one test file name, so the second draft
was refused; the configuration now refuses two rules with the same name and asks for names (FR-002).
