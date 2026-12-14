---
description: Deploy a branch to the live server to test it
argument-hint: <branch>
---

Test branch `$ARGUMENTS` on the server.

"Test on server": run `./deploy/backup.sh`, stop `butterbot-update.timer`, then on the server
`git fetch && git checkout -q -B <branch> origin/<branch> && sudo systemctl restart butterbot`,
and check the journal for `Loaded N features` and no errors.
