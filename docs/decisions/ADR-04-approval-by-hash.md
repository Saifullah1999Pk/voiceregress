# ADR-04: Approval by content hash

**Status**: accepted, 2026-12-21

## Decision

An approval holds the approver's name, the time and a SHA-256 of the test without its approval. A test that fails to fail on the original call cannot be approved.

## Why

An edited test silently keeps no approval. The name is a record, not proof of identity: the pull request review is the real check.
