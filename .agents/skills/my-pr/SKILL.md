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
   `git log <base>..HEAD`). If there is no remote or `gh` is not
   authenticated, say so and stop.
2. <a id="sync-base"></a>When the base has commits that the branch lacks, take
   them in and run the project's checks again. Use `git rebase <base>` before
   the first push. After it, use `git merge <base>` with a `chore:` message,
   because a rebase needs a force-push. Use `git merge` also when the branch
   has a merge commit of the base. A rebase drops that commit and raises its
   conflict again. On a conflict, keep the intent of both sides. When you cannot
   tell it, abort and ask. When no user can answer, push without the new base,
   and name the conflict in the body and the report. Do this once per push, here
   or in `my-build`. When the base moves again and still merges cleanly, go on
   and say so.
3. Draft a PR title (concise, imperative) and a body: a short "what & why"
   summary, notable changes as bullets, and testing notes or follow-ups.
4. Push. GitHub needs a branch for a pull request, and the worktree already has
   one with its own name. Check it with `git branch --show-current`. If that
   prints nothing or the repo's default branch, run
   `git switch -c worktree-<task>` first. Then run `git push -u origin HEAD`.
   If Git reports `unable to write upstream branch configuration` but the
   remote updated, the push is done. Also ignore the hint to set the upstream
   again. Do not push again or delete a lock file.
   Name the branch in later `gh` commands: `gh pr view <branch>`,
   `gh pr checks <branch>`, `gh pr create --head <branch>`.
5. Check whether an open PR exists for this work (`gh pr view`). If none
   exists, open it with `gh pr create`. If one exists, update its title
   and body with `gh pr edit`. With the shell, write the body to a file in
   `$(git rev-parse --git-dir)`. Pass its full path with `--body-file`, and
   delete it after. `gh` can run outside the sandbox, where `$TMPDIR` differs.
6. <a id="ci-status"></a>Check CI once with `gh pr checks`. Read the output,
   not the exit code. Exit 1 can mean a failure or no checks, 8 means pending,
   and cancelled checks alone give 0. If no check shows just after a push,
   wait 30 seconds and read once more. Report pass, fail, queued, or none.
   Name and link each failure. A cancelled check is a failure. The result none
   is normal. Do not use `--watch`, wait longer, or fix.
7. Report the PR URL and the CI result.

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
  `--source-branch <branch>`. `glab` takes the body text with `-d` in place
  of `--body-file`.
