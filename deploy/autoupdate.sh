#!/usr/bin/env bash
# Deploy main once it has moved on and its GitHub checks passed.
# Run every 5 minutes by butterbot-update.timer; log: journalctl -u butterbot-update
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="BrianCheung1/butterbotrevamped"

git fetch -q origin main
current=$(git rev-parse HEAD)
latest=$(git rev-parse origin/main)
[ "$current" = "$latest" ] && exit 0

status=$(.venv/bin/python deploy/check_status.py "$REPO" "$latest")
short=${latest:0:7}
case "$status" in
    success) ;;
    pending|none)
        echo "main is at $short; waiting for its checks ($status)"
        exit 0 ;;
    *)
        # Say it once per commit, not every 5 minutes.
        if [ "$(cat .deploy-skipped 2>/dev/null)" != "$latest" ]; then
            echo "main is at $short but its checks $status; not deploying it"
            echo "$latest" > .deploy-skipped
        fi
        exit 0 ;;
esac

git merge --ff-only -q origin/main
.venv/bin/pip install -q -r requirements.txt
sudo systemctl restart butterbot
echo "deployed $short: $(git log -1 --format=%s)"
