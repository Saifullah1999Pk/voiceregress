# ADR-01: Versioned schemas

**Status**: accepted, 2026-12-21

## Decision

A call record and a test case each carry `schema_version`. A new optional field keeps the version. Any other change raises it, and the new release still reads the previous version. Readers keep unknown fields and warn about them. Since ADR-09, a test with an unknown field is not approved and not run: the field may change what is replayed.

## Why

Same rule as agent-harness ADR-03. Files written today must stay readable.
