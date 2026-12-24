- Stack: Python (FastAPI, Pydantic, SQLite) + clean single-file HTML/JS/CSS frontend.
- Performance: Prioritize runtime efficiency (O(n) over O(n^2), generators/itertools) over shortcuts.
- UI: Distinct custom components, clean spacing, blue/purple palette. Never use red accents.
- Scope: Edit only files required for the current step. Never rewrite working code unprompted.

## Feature map
- Read `FEATURE_MAP.md` first: it says which file and function owns each feature, with a "Where to change X" table. Search only when the map has no answer, then add that answer to the map.
- When a change adds, moves, renames or removes a feature, file, entry point, API route or tunable constant, update its block in `FEATURE_MAP.md` in the same commit.
- Before committing, run `python scripts/check_feature_map.py`. It must print 0 broken; add any UNMAPPED file it lists to a feature block.

## Types and lint
- Strict types and lint must pass before every commit: run `bash scripts/check.sh` and check it exits 0. CI runs the same script and blocks code that fails.
- Type every new function's parameters and return value. No `Any` unless a library forces it.
- Never silence a check to get green: no bare `# type: ignore` or `# noqa`. If one is truly needed, give the error code and a reason on the same line. Never loosen the ruff or mypy config; fix the code.
- Here: config is `backend/pyproject.toml`; run from the repo root after `pip install -r backend/requirements-dev.txt` (or a `backend/.venv`). Models use typed `Mapped[...]` columns: keep new columns typed.
