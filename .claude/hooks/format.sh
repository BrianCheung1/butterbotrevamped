#!/usr/bin/env bash
# PostToolUse (Edit/Write): ruff format the edited file when it's Python.
. "$(dirname "$0")/venv.sh"
file=$("$VENV/python" -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))')
case "$file" in
  *.py) [ -f "$file" ] && "$VENV/ruff" format -q "$file" ;;
esac
exit 0
