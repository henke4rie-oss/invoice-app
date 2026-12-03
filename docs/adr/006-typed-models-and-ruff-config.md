# 006: Typed SQLAlchemy models and FastAPI-aware ruff settings

## Context
mypy reported dozens of errors because the models used the old `Column(...)` style, so every attribute looked like a `Column` object instead of a plain value.

## Decision
Models use `Mapped[...]` with `mapped_column(...)`. The generated Postgres DDL was compared before and after and is identical, so no migration is needed. Ruff's `extend-immutable-calls` lists FastAPI's `Depends`, `Query`, `Body`, `File` and `Form`, because the framework expects those calls in argument defaults (rule B008 would otherwise flag every endpoint).

## Consequences
New columns must carry a `Mapped[...]` annotation; use `Mapped[str | None]` for nullable ones.
