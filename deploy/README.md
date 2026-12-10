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
| Backups | `~/butterbotrevamped/backups/` (daily, last 14 kept) |
| Auto-deploy log | `journalctl -u butterbot-update` |
| Pause auto-deploy | `sudo systemctl stop butterbot-update.timer` (`start` to resume) |

## 4. Deploy on merge

Every 5 minutes `butterbot-update.timer` checks GitHub. When `main` has a new
commit **and its checks (lint + tests) have passed**, the server pulls it,
installs any new packages and restarts the bot. A commit whose checks failed is
never deployed; the log says so once. While checks are still running it waits.

So the whole flow is: merge the PR, and the bot is on the new code within about
5 minutes of the checks finishing.
