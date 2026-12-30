# ADR-11: Audio then agent

**Status**: accepted, 2026-12-30. Adds to ADR-08.

## Decision

A third mode, `audio_then_agent`, still schema version 1. Its test holds a clip, the one caller line in it (what the
caller really said), the conversation before it, at least one check of what the agent did, and optionally `heard`
and `heard_number`. A run plays the clip into the project's recogniser, gives what it heard to the project's agent as
the caller's line, and judges the agent's first step. The agent's checks are judged against what the caller said;
the hearing checks against what was heard. Heard nothing is a failure and the agent is not run; the recogniser's or
the agent's error is could not run, naming which.

`verify` judges the line as heard on the call and the agent's reply on the call; the agent's step must fail there.
`approve` needs `--listened`. `draft-audio --then` runs `argument_said` rules on the call with the line as the caller
said it, and the other rules on the call as it went.

## Why

ADR-08 keeps a hearing result from standing in for a decision. This mode keeps that: each check is judged on its
own input, and a reason about the agent's step says what was heard. Judged against what was heard, an agent that
confirmed a misheard price would pass, as it did what it was told; the mistake the caller meets is the decision, so
the decision is judged against what was said. A new mode, not new fields on an audio test: an older release refuses
the mode (ADR-07), and audio and transcript tests keep their rules unchanged. The chain composes the project's own
audio and transcript drivers, so the core imports no framework. For the same reason the numbers the agent used are
checked against the line as said: on the call itself an agent that did what it misheard breaks no rule. The other
rules see the call as it went: run on the line as said, `asked_again` would make asking again after a mishearing,
the right thing to do, a failure.
