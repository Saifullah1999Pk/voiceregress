# ADR-05: A failure is not an error

**Status**: accepted, 2026-12-21

## Decision

Exit code 1 means the agent gave a wrong answer. Exit code 2 means a test could not run. When repeats give both, the failure wins.

## Why

CI can tell a regression from an outage.
