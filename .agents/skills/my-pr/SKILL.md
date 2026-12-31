---
name: my-pr
description: >-
  Open or update a pull request for the work in this worktree. TRIGGER —
  invoke whenever the user asks to open/create a pull request or put work
  up for review (e.g. "open a PR", "ship this", "put this up for review"),
  when the work in the worktree is done, when `my-build` reaches its pull
  request step, or when the user asks to fix a failed CI check on the pull
  request.
---

Prepare a pull request for the work in this worktree.

## Process

For a request to fix a failed CI check, do [step 8](#ci-fix) before steps 1
to 7. Do not rewrite the body first.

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
   summary, notable changes as bullets, and testing notes or follow-ups. The
   user decides the merge from the body, so also give:
   - <a id="review-line"></a>A review line: the reviewer verdict, and whether a
     reviewer saw the later fixes. Write "No independent review" for work or a
     later commit that no reviewer looked at.
   - The checks that ran, with their results.
   - The open defects, in the order of `my-build`
     [Report back](~/.agents/skills/my-build/SKILL.md#report-back).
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
   exists, open it with `gh pr create`. If one exists, read its body first
   (`gh pr view <branch> --json body`). Then update its title and body with
   `gh pr edit`. Keep what still holds, such as open defects, the verdict,
   ticket closing links, and a conflict note. The new body still needs all that
   step 3 lists. Claim a verdict or a check only with evidence from this session
   or the old body. Do not give a check result for an older commit as current.
   With the shell, write the body to a file in
   `$(git rev-parse --git-dir)`. Pass its full path with `--body-file`, and
   delete it after. `gh` can run outside the sandbox, where `$TMPDIR` differs.
6. <a id="ci-status"></a>Check CI once with `gh pr checks`. Read the output,
   not the exit code. Exit 1 can mean a failure or no checks, 8 means pending,
   and cancelled checks alone give 0. If no check shows just after a push,
   wait 30 seconds and read once more. Report pass, fail, queued, or none.
   Name and link each failure. A cancelled check is a failure. The result none
   is normal. Do not use `--watch`, wait longer, or fix.
7. Report the PR URL and the CI result.
8. <a id="ci-fix"></a>To fix a failed CI check, work in the PR's worktree. When
   it is gone, make one from the PR branch, not from `origin/HEAD`. When the PR
   is merged or closed, use a new worktree and a new PR, and say so. Read the
   log with `gh run view <run-id> --log-failed`. Fix it as a
   [small change](~/.agents/references/orchestration.md#small-change) or with
   `my-build`. Then run this skill again. Fix once per request. That run does
   not start another fix.

## Rules

- The trigger to run this skill is the permission to push and to open or
  update the PR. Do not ask for confirmation, even when CI deploys the PR
  to a dev, preview, or staging environment.
- Never push to the default branch.
- Never force-push to update the PR without asking first, even when nothing
  else uses it.
- Do not include secrets or internal-only notes in the PR body.
- <a id="public-security"></a>In a public repo, keep an exploitable security
  defect out of all public text: the PR title and body with its follow-ups, a
  commit message, and an issue. Report it in chat.
- On a GitLab remote, use `glab` in place of `gh`, `mr` in place of `pr`, and
  `update` in place of `edit`. Read the body with `glab mr view <branch>`.
  Check CI with
  `glab ci status --branch <branch>`. Read a failed log with
  `glab ci trace <job-id>`. Give `glab mr create`
  `--source-branch <branch>`. `glab` takes the body text with `-d` in place
  of `--body-file`.
