---
name: my-pr
description: >-
  Push the branch and open or update a pull request. TRIGGER — invoke
  whenever the user asks to open/create a pull request or put a branch
  up for review (e.g. "open a PR", "ship this branch", "put this up for
  review"), when work on a branch is done, or when `my-build` reaches its
  pull request step.
---

Prepare a pull request for the current branch.

## Process

1. Determine the base branch (the one the user named, else the repo's
   default). Run `git fetch origin`, because the local base branch can be old.
   Review the full diff against it (`git diff origin/<base>...HEAD`,
   `git log`). Check whether the base has moved since the branch diverged.
   Flag likely conflicts. If there is no remote or `gh` is not
   authenticated, say so and stop.
2. Draft a PR title (concise, imperative) and a body: a short "what & why"
   summary, notable changes as bullets, and testing notes or follow-ups.
3. Push the branch with a normal `git push`.
4. Check whether an open PR exists for the branch (`gh pr view`). If none
   exists, open it with `gh pr create`. If one exists, update its title
   and body with `gh pr edit`.
5. Report the PR URL.

## Rules

- The trigger to run this skill is the permission to push and to open or
  update the PR. Do not ask for confirmation, even when CI deploys the PR
  to a dev, preview, or staging environment.
- Never force-push to update the PR without asking first, even for a branch
  that only this PR uses.
- Do not include secrets or internal-only notes in the PR body.
