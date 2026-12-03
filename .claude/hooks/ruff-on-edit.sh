#!/usr/bin/env bash
root="$(cd "$(dirname "$0")/../.." && pwd)"
file="$(python3 -c 'import json,sys
try:
    print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))
except Exception:
    print("")')"
case "$file" in
  *.py)
    "$root/backend/venv/bin/ruff" format "$file" >/dev/null 2>&1
    "$root/backend/venv/bin/ruff" check --fix "$file" >/dev/null 2>&1
    ;;
esac
exit 0
