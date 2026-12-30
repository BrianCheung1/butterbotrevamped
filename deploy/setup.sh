#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu server (e.g. Oracle Cloud Always Free).
# Run as the default user (ubuntu), from anywhere:
#   bash <(curl -fsSL https://raw.githubusercontent.com/BrianCheung1/butterbotrevamped/main/deploy/setup.sh)
# Safe to run again. Doesn't touch .env or the database.
set -euo pipefail

REPO_URL="https://github.com/BrianCheung1/butterbotrevamped.git"
APP_DIR="$HOME/butterbotrevamped"

echo "==> System packages (git, Python 3.13)"
sudo apt-get update -y
sudo apt-get install -y git software-properties-common ffmpeg  # ffmpeg: music (decision 0014)
if ! command -v python3.13 >/dev/null; then
    sudo add-apt-repository -y ppa:deadsnakes/ppa
    sudo apt-get update -y
fi
sudo apt-get install -y python3.13 python3.13-venv

echo "==> Code"
if [ -d "$APP_DIR/.git" ]; then
    git -C "$APP_DIR" pull --ff-only origin main
else
    git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

echo "==> Python environment"
[ -x .venv/bin/python ] || python3.13 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q

echo "==> Service (starts at boot, restarts if it stops) and auto-deploy"
for unit in butterbot.service butterbot-update.service butterbot-update.timer; do
    sed "s|__USER__|$USER|g; s|__DIR__|$APP_DIR|g" "deploy/$unit" \
        | sudo tee "/etc/systemd/system/$unit" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable butterbot >/dev/null
# Deploys main each time it moves on and its GitHub checks have passed.
sudo systemctl enable --now butterbot-update.timer >/dev/null

echo "==> Daily database backup at 04:30 (keeps 14)"
( crontab -l 2>/dev/null | grep -v 'deploy/backup.sh' || true
  echo "30 4 * * * $APP_DIR/deploy/backup.sh >> $APP_DIR/backups.log 2>&1" ) | crontab -
chmod +x deploy/*.sh

echo
if [ -f .env ]; then
    sudo systemctl restart butterbot
    echo "Done. The bot is running: systemctl status butterbot"
else
    echo "Done. Next: put your .env in $APP_DIR (and database/database.db if you"
    echo "have one), then: sudo systemctl start butterbot"
fi
