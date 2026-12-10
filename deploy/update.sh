#!/usr/bin/env bash
# Deploy the latest main: pull, install dependencies, restart.
#   ~/butterbotrevamped/deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only origin main
.venv/bin/pip install -r requirements.txt -q
sudo systemctl restart butterbot
sleep 5
systemctl --no-pager --lines=5 status butterbot
