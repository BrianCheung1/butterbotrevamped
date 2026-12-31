#!/usr/bin/env bash
# Copies the ButterBot server's newest nightly database copy to this PC,
# gzipped, and keeps the last 14. Runs every hour from cron: it only
# downloads when today's copy isn't here yet, so a night the PC was off
# is caught up the next time it's on.
set -euo pipefail
dest="$HOME/butterbot-backups"
mkdir -p "$dest"
newest=$(ssh -o BatchMode=yes -o ConnectTimeout=20 butterbot \
  'ls -1t ~/butterbotrevamped/backups/database-*.db | head -1')
name=$(basename "$newest" .db)
[ -s "$dest/$name.db.gz" ] && exit 0
tmp="$dest/.$name.db.gz.part"
ssh -o BatchMode=yes butterbot "gzip -c '$newest'" > "$tmp"
gzip -t "$tmp"  # a broken download isn't kept
mv "$tmp" "$dest/$name.db.gz"
ls -1t "$dest"/database-*.db.gz | tail -n +15 | xargs -r rm --
echo "$(date -Is) pulled $name ($(du -h "$dest/$name.db.gz" | cut -f1))"
