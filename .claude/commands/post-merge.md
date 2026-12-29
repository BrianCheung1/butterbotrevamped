---
description: Put the server back on main after a merge
argument-hint: <merged branch>
---

After merging `$ARGUMENTS`, as separate commands (never chained onto `gh pr merge`):

1. On the server: `git checkout -q main`, delete the branch, then
   `sudo systemctl start butterbot-update.timer` and
   `sudo systemctl start --no-block butterbot-update.service`.
2. Wait about 100 seconds; the deploy waits for the merge commit's checks to pass.
   `journalctl -u butterbot-update` must show "deployed <sha>" with the merge commit's sha,
   and `journalctl -u butterbot` "Loaded N features". Until then the server runs the old code.
   With a new `CHANGELOG.md` version, also look for "Announced v<version>".
3. Locally: `git checkout main && git pull`.
4. Update the ButterBot status line in memory with the PR number, version and "live".
