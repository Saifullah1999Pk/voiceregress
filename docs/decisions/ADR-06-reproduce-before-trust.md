# ADR-06: Reproduce before trusting

**Status**: accepted, 2026-12-21

## Decision

A failure becomes a test only after a counted number of replays has shown it again. A record lists its known `gaps`.

## Why

The first call chosen, 20261217-123240, failed 0 of 18 replays because its record is incomplete (specs/001-first-failure/research.md). Without a count, that test would have passed forever and proven nothing.
