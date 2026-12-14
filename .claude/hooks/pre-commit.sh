#!/usr/bin/env bash
# PreToolUse (Bash): before a git commit, run ruff check and pytest; exit 2 blocks it.
. "$(dirname "$0")/venv.sh"
cmd=$("$VENV/python" -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))')
echo "$cmd" | grep -Eq '(^|[;&|[:space:]])git([[:space:]]+-[^[:space:]]+)*[[:space:]]+commit' || exit 0
if ! out=$("$VENV/ruff" check . 2>&1); then
  echo "Commit blocked: ruff check failed." >&2; echo "$out" | tail -30 >&2; exit 2
fi
if ! out=$("$VENV/python" -m pytest -q 2>&1); then
  echo "Commit blocked: pytest failed." >&2; echo "$out" | tail -30 >&2; exit 2
fi
exit 0
