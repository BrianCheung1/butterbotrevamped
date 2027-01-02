# Hosting ButterBot 24/7 on Oracle Cloud (Always Free)

The bot runs as a systemd service on a free Ubuntu server: it starts at boot,
restarts if it stops, backs the database up every day, and deploys each merge
to `main` by itself.

## 1. Create the server (in the Oracle Cloud console)

1. Sign up at <https://cloud.oracle.com>. A card is needed to verify you; Always
   Free resources aren't charged. Pick a **home region** near you; it can't be
   changed later.
2. Optional but recommended: **Upgrade to Pay As You Go** (Billing). Always Free
   resources stay free, and Oracle no longer reclaims "idle" free servers (a
   small bot like this uses very little CPU, so it can look idle). Add a budget
   alert of $1 to be safe.
3. **Compute → Instances → Create instance**
   - Image: **Canonical Ubuntu 24.04**
   - Shape: **Ampere VM.Standard.A1.Flex**, 1 OCPU, 6 GB memory (Always Free).
     If it says "out of capacity", use **VM.Standard.E2.1.Micro** (also free;
     plenty for this bot), or try again later.
   - Networking: the defaults (new network, **assign a public IPv4 address**).
   - SSH keys: **Paste public key** and paste the key you were given.
4. Create it, wait until it's **Running**, and copy its **Public IP address**.

No ports need opening: the bot only connects out to Discord.

## 2. Set it up

From a computer with the matching private key:

```bash
ssh ubuntu@<public-ip>
bash <(curl -fsSL https://raw.githubusercontent.com/BrianCheung1/butterbotrevamped/main/deploy/setup.sh)
```

Then copy the bot's secrets and data across (from the old computer, with the
bot stopped there so the database isn't changing):

```bash
scp .env ubuntu@<public-ip>:butterbotrevamped/.env
scp database/database.db ubuntu@<public-ip>:butterbotrevamped/database/database.db
ssh ubuntu@<public-ip> sudo systemctl start butterbot
```

Only run the bot in one place at a time: two copies would answer every command
twice and fight over the database.

## 3. Day to day

| What | Command (on the server) |
|---|---|
| Is it running? | `systemctl status butterbot` |
| Live log | `journalctl -u butterbot -f` |
| Deploy `main` now (skips the wait) | `~/butterbotrevamped/deploy/update.sh` |
| Restart | `sudo systemctl restart butterbot` |
| Backups on the server | `~/butterbotrevamped/backups/` (daily at 04:30, last 14 kept) |
| Backups off the server | The 🗄️ Backups channel in Discord (nightly at 04:45 UTC; `/backup` posts one now) |
| Auto-deploy log | `journalctl -u butterbot-update` |
| Pause auto-deploy | `sudo systemctl stop butterbot-update.timer` (`start` to resume) |

## 4. Deploy on merge

Every minute `butterbot-update.timer` checks GitHub. When `main` has a new
commit **and its checks (lint + tests) have passed**, the server pulls it,
installs any new packages and restarts the bot. While the checks are still
running it keeps watching every 15 seconds (for up to 5 minutes, then once
every 5 minutes), so it deploys within seconds of them passing. A commit whose
checks failed isn't deployed (the log says so once); it's looked up again
every 5 minutes, so re-running the checks on GitHub and passing deploys it.

So the whole flow is: merge the PR, and the bot is on the new code about a
minute later (the checks take about 45 seconds). The crash log channel then
shows **🆕 Butterbot updated** with the PRs merged since the last start.

After changing `deploy/butterbot-update.timer` or `.service`, re-run
`deploy/setup.sh` on the server: a deploy updates the code, not the installed
systemd units.

## 5. Backups, and if the server dies

Two kinds of backup run:

- **On the server**, every night: `deploy/backup.sh` keeps the last 14 days in
  `~/butterbotrevamped/backups/`. Good for undoing a bad update; lost with
  the server.
- **In Discord**, every 6 hours (04:45, 10:45, 16:45, 22:45 UTC): the bot posts a checked, gzipped copy (`butterbot-<date>.db.gz`)
  to the 🗄️ **Backups** channel. Connect it in `/settings notifications` (only the bot
  owner sees the option) in a channel only you can see: it holds every
  player's game data. The bot needs **Attach Files** there. Run `/backup` in
  the development server to post one straight away.

- **On the owner's PC**: `deploy/pull-backup.sh` copies the server's newest
  nightly copy, gzipped, to `~/butterbot-backups/` and keeps the last 14. It
  runs from cron every hour (`17 * * * *`) and downloads only when there's a
  newer copy, so a night the PC was off is caught up when it's on again. It
  reaches the server through the `butterbot` host in `~/.ssh/config`. To
  restore from it, gunzip the newest file and use it as in step 3 below.

To restore from Discord on a new (or the same) server:

1. Set the server up as in step 2, and copy `.env` across.
2. Download the newest `butterbot-….db.gz` from the Backups channel. A backup
   over Discord's upload limit comes in parts (`….db.gz.001`, `.002`, ...), one
   message each (up to 20 MB each; 9.5 MB if Discord refused the bigger size): download them all and join them first,
   `cat butterbot-2026-12-11-0445.db.gz.0* > butterbot-2026-12-11-0445.db.gz`
   (on Windows, 7-Zip opens the `.001` file as one).
3. Unzip it, stop the bot, remove the old database's leftover journal files
   (SQLite would otherwise replay them onto the restored copy), copy it over
   and start the bot:

   ```bash
   gunzip butterbot-2026-12-11-0445.db.gz
   ssh ubuntu@<public-ip> 'sudo systemctl stop butterbot && rm -f butterbotrevamped/database/database.db-wal butterbotrevamped/database/database.db-shm'
   scp butterbot-2026-12-11-0445.db ubuntu@<public-ip>:butterbotrevamped/database/database.db
   ssh ubuntu@<public-ip> sudo systemctl start butterbot
   ```

   (On Windows without `gunzip`, 7-Zip opens `.gz` files.)

At most 6 hours of progress is lost: whatever happened since the last backup.

## 6. The Activity

The Activity (decision 0019) is a page the bot serves on `127.0.0.1:8086`
(`ACTIVITY_PORT`). Tailscale Funnel gives it the public HTTPS address Discord loads it
from. Set it up once:

1. **On the server, install Tailscale and sign in** (it prints a link: open it and log
   in with your Tailscale account):

   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up --hostname butterbot
   ```

2. **Turn on Funnel** for the tailnet when the next command asks (it prints a link to
   the admin console), then forward the port. `--bg` keeps it on after a reboot:

   ```bash
   sudo tailscale funnel --bg 8086
   tailscale funnel status   # shows https://butterbot.<tailnet>.ts.net
   ```

3. **In the Developer Portal** (Butterbot's application):
   - **Activities → Settings:** turn on Activities, and under Supported Platforms tick
     iOS and Android as well as desktop (or `/games` fails on phones with error 50231).
   - **Activities → URL Mappings:** add `/` → `butterbot.<tailnet>.ts.net` (the host
     only, no `https://`).
   - **Activities → Art Assets:** upload `deploy/activity-art/cover.png` as **Cover Art**
     (the Activity Shelf's picture; without it Discord shows a crop of the page; it's
     also shown cropped to 13:11, so the title sits in the middle) and
     `background.png` as **Embedded Background** (behind the grid view in a call; art
     only at the edges). To change one, edit its `.html` (shared look in `art.css`) and
     render it with Chromium a little taller than needed, since headless Chromium
     loses about 30 px off the bottom, then crop: `--headless
     --allow-file-access-from-files --window-size=1280,800` for the cover (crop to
     1280×720), `--window-size=960,620 --force-device-scale-factor=2` for the
     background (crop to 1920×1080).
   - **OAuth2 → Redirects:** add `https://127.0.0.1` and save. The Activity never uses
     it, but Discord won't sign anyone in to an app with no redirect ("Couldn't
     connect" on the page).
   - **OAuth2:** copy the Client Secret into `DISCORD_CLIENT_SECRET` in `.env`, copy
     `.env` across and restart the bot. The log then says
     `Activity page on 127.0.0.1:8086`.

4. **Try it:** type `/games` in a server channel (or pick Butterbot in the 🚀 Apps
   launcher). It should say "Signed in as ..." and show today's
   blackjack run.

The daily games' deals are made from `DISCORD_CLIENT_SECRET` (decision 0020): resetting
the secret changes the day's cards, and a run in progress then goes on with new ones.

The page is down for the few seconds the bot restarts. To check it from the server:
`curl -s 127.0.0.1:8086/api/config` answers with the client id.

