---
description: Deploy a branch to the live server to test it
argument-hint: <branch>
---

Test branch `$ARGUMENTS` on the server.

1. Run `./deploy/backup.sh`, then `sudo systemctl stop butterbot-update.timer` (so the timer
   doesn't deploy `main` over the branch).
2. `git fetch -q origin <branch> && git checkout -q -B <branch> origin/<branch> && sudo systemctl restart butterbot`.
3. After about 25 seconds, `journalctl -u butterbot` must show `Loaded N features` and no
   Traceback. Then try the change in Discord (the #logs channel of the dev server).
4. If it fails to start or the change misbehaves, roll back at once: `git checkout -q main &&
   sudo systemctl restart butterbot`, check `Loaded N features` again, then
   `sudo systemctl start butterbot-update.timer`. Fix the branch and test again.
