# 002: Migrations run at container start under a Postgres advisory lock

## Context
The container runs `alembic upgrade head` before starting the server, and several instances can start at once.

## Decision
`alembic/env.py` takes `pg_advisory_lock(MIGRATION_LOCK_ID)` (an arbitrary constant) before migrating.
If migration fails, the container exits and the deploy is marked failed. On Neon use the DIRECT
(non-pooled) connection string.

## Why
Concurrent runs queue behind the lock instead of racing. The lock belongs to the DB session, so the
implicit transaction is committed right after taking it. Advisory locks do not work reliably through
Neon's pooler.
