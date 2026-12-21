# ADR-07: A new kind of check keeps the schema version

**Status**: accepted, 2026-12-22. Adds to ADR-01.

## Decision

Adding a kind of `check` to test cases does not raise `schema_version`. An older release refuses a test that uses it and names the kind it does not know; `run` then exits with 2.

## Why

Raising the version would make an older release refuse every new test, also those it understands. What matters is that a check nobody evaluates can never count as passed, and a refusal guarantees that.
