#!/usr/bin/env bash
set -u

root=$(git rev-parse --show-toplevel 2>/dev/null || (cd "$(dirname "$0")/.." && pwd))
cd "$root" || exit 1
fix=0
[ "${1:-}" = "--fix" ] && fix=1
fail=0
ran=0

run() {
  echo "-> $*"
  if ! "$@"; then
    echo "FAILED: $*" >&2
    fail=1
  fi
}

pick_python() {
  local dir=$1
  for cand in "$root/$dir/.venv/bin/python" "$root/.venv/bin/python"; do
    [ -x "$cand" ] && { echo "$cand"; return; }
  done
  command -v python3 || command -v python
}

tool() {
  local py=$1 name=$2
  shift 2
  if "$py" -c "import $name" 2>/dev/null; then
    "$py" -m "$name" "$@"
  elif command -v "$name" >/dev/null 2>&1; then
    "$name" "$@"
  else
    echo "$name is not installed. Install the dev requirements first." >&2
    return 1
  fi
}

in_dir() {
  local d=$1
  shift
  (cd "$d" && "$@")
}

dirs=(.)
for d in */; do
  d=${d%/}
  case "$d" in node_modules | .venv | venv | dist | build | templates) continue ;; esac
  git check-ignore -q "$d" 2>/dev/null && continue
  dirs+=("$d")
done

for d in "${dirs[@]}"; do
  if [ -f "$d/pyproject.toml" ] && grep -q '^\[tool\.mypy\]' "$d/pyproject.toml"; then
    py=$(pick_python "$d")
    ran=1
    echo "== Python: $d"
    if [ "$fix" -eq 1 ]; then
      in_dir "$d" tool "$py" ruff check --fix . || true
      in_dir "$d" tool "$py" ruff format . || true
    fi
    run in_dir "$d" tool "$py" ruff check .
    run in_dir "$d" tool "$py" ruff format --check .
    if grep -q '^files[[:space:]]*=' "$d/pyproject.toml"; then
      run in_dir "$d" tool "$py" mypy
    else
      run in_dir "$d" tool "$py" mypy .
    fi
  fi
  if [ -f "$d/package.json" ]; then
    has_tc=$(grep -c '"typecheck"[[:space:]]*:' "$d/package.json")
    has_lint=$(grep -c '"lint"[[:space:]]*:' "$d/package.json")
    [ "$has_tc" -eq 0 ] && [ "$has_lint" -eq 0 ] && continue
    ran=1
    echo "== JS/TS: $d"
    if [ "$fix" -eq 1 ] && [ "$has_lint" -gt 0 ]; then
      (cd "$d" && npm run --silent lint -- --fix) || true
    fi
    [ "$has_tc" -gt 0 ] && run npm --prefix "$d" run --silent typecheck
    [ "$has_lint" -gt 0 ] && run npm --prefix "$d" run --silent lint
  fi
done

if [ "$ran" -eq 0 ]; then
  echo "No checks configured: add [tool.mypy] to pyproject.toml or a typecheck/lint script to package.json." >&2
  exit 1
fi
if [ "$fail" -ne 0 ]; then
  echo "Checks FAILED. Fix the errors above before committing." >&2
  exit 1
fi
echo "All type and lint checks passed."
