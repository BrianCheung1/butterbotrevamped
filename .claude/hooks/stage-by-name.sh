#!/usr/bin/env bash
# PreToolUse (Bash): block `git add -A`, `git add --all` and `git add .`, so only files
# named on purpose get staged in this public repository (a stray editor lock file of
# .env was once pushed that way). Exit 2 blocks the command.
. "$(dirname "$0")/venv.sh"
cmd=$("$VENV/python" -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))')
if echo "$cmd" | grep -Eq '(^|[;&|[:space:]])git([[:space:]]+-[^[:space:]]+([[:space:]]+[^-;&|[:space:]][^;&|[:space:]]*)?)*[[:space:]]+add([[:space:]]+[^;&|[:space:]]+)*[[:space:]]+(-A|--all|\.|\*|:/)([;&|[:space:]]|$)'; then
  echo "Blocked: stage files by name (git add path/to/file ...), so nothing stray is committed. git status shows what changed." >&2
  exit 2
fi
exit 0
