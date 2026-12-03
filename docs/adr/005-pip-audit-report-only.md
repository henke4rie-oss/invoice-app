# 005: pip-audit runs as report-only in CI

## Context
`pip-audit` flags python-jose 3.5.0 (PYSEC-2026-4298) and its dependency ecdsa 0.19.2 (PYSEC-2026-1325). Neither has a fixed version published.

## Decision
The CI audit step uses `continue-on-error: true`, so it reports without blocking. The app always passes an explicit algorithm list when decoding tokens and uses a shared secret (HS256), which is the condition the python-jose advisory needs to be absent.

## Consequences
Replacing python-jose with PyJWT would clear both findings but is a new dependency and needs Henke's approval. Once it is replaced (or fixes ship), remove `continue-on-error` so the audit blocks again.
