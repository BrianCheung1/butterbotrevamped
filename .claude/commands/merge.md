---
description: Merge a PR, only after the owner says "merge"
argument-hint: <PR number>
---

Merge PR `$ARGUMENTS`.

**Merge only when the owner says "merge".** First check the PR's head on GitHub matches the
pushed commit (`gh api repos/<owner>/<repo>/pulls/N -q .head.sha`) and its checks passed,
then `gh pr merge N --merge --delete-branch --match-head-commit <sha>`.

Then follow `/post-merge`.
