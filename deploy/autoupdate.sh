#!/usr/bin/env bash
# Deploy main once it has moved on and its GitHub checks passed.
# Run every minute by butterbot-update.timer; log: journalctl -u butterbot-update
# While the checks are still running it keeps watching (every 15 seconds, for
# up to 5 minutes), so a merge goes live about a minute after it's made.
# GitHub allows 60 status lookups an hour without a token, so a commit whose
# checks failed, or are still unfinished after a full watch, is looked up only
# once every 5 minutes (in case they're re-run and pass).
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="BrianCheung1/butterbotrevamped"
WATCH_EVERY=${WATCH_EVERY:-15}  # seconds between looks while checks run
WATCH_FOR=${WATCH_FOR:-300}   # then leave it to the next run

git fetch -q origin main
current=$(git rev-parse HEAD)
latest=$(git rev-parse origin/main)
[ "$current" = "$latest" ] && exit 0
short=${latest:0:7}

# Failed, or already watched for a full run: one look every 5 minutes.
watch_for=$WATCH_FOR
for mark in .deploy-skipped .deploy-watched; do
    if [ "$(cat "$mark" 2>/dev/null)" = "$latest" ]; then
        [ -n "$(find "$mark" -mmin -5)" ] && exit 0
        watch_for=0
    fi
done

waited=0
while :; do
    status=$(.venv/bin/python deploy/check_status.py "$REPO" "$latest")
    # "none": GitHub hasn't registered the checks yet; same as pending.
    case "$status" in pending|none) ;; *) break ;; esac
    if [ "$waited" -ge "$watch_for" ]; then
        if [ "$(cat .deploy-watched 2>/dev/null)" != "$latest" ]; then
            echo "main is at $short; its checks are still running ($status), will look again"
        fi
        echo "$latest" > .deploy-watched  # (re)starts the 5 minutes
        exit 0
    fi
    sleep "$WATCH_EVERY"
    waited=$((waited + WATCH_EVERY))
done

if [ "$status" != "success" ]; then
    if [ "$(cat .deploy-skipped 2>/dev/null)" != "$latest" ]; then
        echo "main is at $short but its checks $status; not deploying it"
    fi
    echo "$latest" > .deploy-skipped  # (re)starts the 5 minutes
    exit 0
fi

git merge --ff-only -q origin/main
.venv/bin/pip install -q -r requirements.txt
sudo systemctl restart butterbot
echo "deployed $short after ${waited}s of checks: $(git log -1 --format=%s)"
