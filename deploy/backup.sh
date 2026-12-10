#!/usr/bin/env bash
# A consistent copy of the database (safe while the bot runs); keeps 14.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
stamp=$(date +%Y-%m-%d)
.venv/bin/python - "$stamp" <<'PY'
import sqlite3, sys
src = sqlite3.connect("database/database.db")
dst = sqlite3.connect(f"backups/database-{sys.argv[1]}.db")
src.backup(dst)
dst.close(); src.close()
PY
ls -1t backups/database-*.db | tail -n +15 | xargs -r rm --
echo "$(date -Is) backup ok"
