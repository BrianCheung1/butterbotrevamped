---
description: Put the server back on main after a merge
argument-hint: <merged branch>
---

After merging `$ARGUMENTS`:

After merging: put the server back on `main` (`git checkout -q main`, delete the branch)
and start the timer. It deploys the merge within about a minute of its checks passing, and
the crash log lists what changed. Don't chain server steps onto `gh pr merge` in one command.
Then check it really deployed: `journalctl -u butterbot-update` should show
"deployed <sha>" with the merge commit's sha. Until it does, the server is still on the old code.
