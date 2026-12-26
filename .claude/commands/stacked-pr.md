---
description: Merge a base PR that another PR is stacked on
argument-hint: <stacked PR number> <base PR number>
---

Stacked PRs: `$ARGUMENTS`.

A PR built on another branch (stacked): before merging the base PR, point the stacked one
at `main` (`gh api -X PATCH repos/BrianCheung1/butterbotrevamped/pulls/N -f base=main`;
`gh pr edit` fails on this repo), so deleting the base branch can't close it. Then
merge the base, then the stacked one.

Each merge follows `/merge`.
