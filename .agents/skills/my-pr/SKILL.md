---
name: my-pr
description: >-
  Open or update a pull request for the work in this worktree. TRIGGER —
  invoke whenever the user asks to open/create a pull request or put work
  up for review (e.g. "open a PR", "ship this", "put this up for review"),
  when the work in the worktree is done, or when `my-build` reaches its
  pull request step.
---

Prepare a pull request for the work in this worktree.

## Process

1. Run `git fetch origin`. The base is the one the user named, else
   `origin/HEAD`. Review the full diff against it (`git diff <base>...HEAD`,
   `git log <base>..HEAD`). Check whether the base has moved since the worktree
   was made. Flag likely conflicts. If there is no remote or `gh` is not
   authenticated, say so and stop.
2. Draft a PR title (concise, imperative) and a body: a short "what & why"
   summary, notable changes as bullets, and testing notes or follow-ups.
3. Push. GitHub needs a branch for a pull request, and the worktree already has
   one with its own name. Check it with `git branch --show-current`. If that
   prints nothing or the repo's default branch, run
   `git switch -c worktree-<task>` first. Then run `git push -u origin HEAD`.
   If Git reports `unable to write upstream branch configuration` but the
   remote updated, the push is done. Do not push again or delete a lock file.
   Name the branch in later `gh` commands: `gh pr view <branch>`,
   `gh pr checks <branch>`, `gh pr create --head <branch>`.
4. Check whether an open PR exists for this work (`gh pr view`). If none
   exists, open it with `gh pr create`. If one exists, update its title
   and body with `gh pr edit`.
5. <a id="ci-status"></a>Check CI once with `gh pr checks`. Read the output,
   not the exit code. Exit 1 can mean a failure or no checks, 8 means pending,
   and cancelled checks alone give 0. If no check shows just after a push,
   wait 30 seconds and read once more. Report pass, fail, queued, or none.
   Name and link each failure. A cancelled check is a failure. The result none
   is normal. Do not use `--watch`, wait longer, or fix.
6. Report the PR URL and the CI result.

## Rules

- The trigger to run this skill is the permission to push and to open or
  update the PR. Do not ask for confirmation, even when CI deploys the PR
  to a dev, preview, or staging environment.
- Never push to the default branch.
- Never force-push to update the PR without asking first, even when nothing
  else uses it.
- Do not include secrets or internal-only notes in the PR body.
- On a GitLab remote, use `glab` in place of `gh`, `mr` in place of `pr`, and
  `update` in place of `edit`. Check CI with
  `glab ci status --branch <branch>`. Give `glab mr create`
  `--source-branch <branch>`.
