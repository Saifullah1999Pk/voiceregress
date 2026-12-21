# ADR-02: Replay one turn

**Status**: accepted, 2026-12-21

## Decision

A test loads the recorded conversation up to the failure, plays the caller's next lines and judges the agent's next response. Nothing after that is replayed.

## Why

Once a fixed agent answers differently, the caller's later recorded lines no longer fit.
