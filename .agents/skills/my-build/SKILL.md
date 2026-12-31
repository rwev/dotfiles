---
name: my-build
description: >-
  Break a task into a reviewed, subagent-executed build loop. TRIGGER —
  invoke whenever the user wants a non-trivial task actually implemented
  end-to-end, not just planned (e.g. "build X", "implement X", "let's
  get this done"). SKIP for read-only planning — use my-plan instead.
compatibility: Requires native subagents and _my-explorer, _my-implementer, and _my-reviewer roles, except for a small change.
---

Task: the thing the user just asked to have built.

First decide if the task is a
[small change](~/.agents/references/orchestration.md#small-change). If it is,
follow that section and skip the rest of this file.

Before the build loop, check native subagents and `_my-explorer`,
`_my-implementer`, and `_my-reviewer`. If any are missing,
report `Unsupported: my-build requires native subagents and its explorer,
implementer, and reviewer roles` and stop. Do not replace
delegation with sequential inline work or self-review.

Read [orchestration](~/.agents/references/orchestration.md) first. Follow
its [Build loop detail](~/.agents/references/orchestration.md#build-loop-detail)
for `NEEDS_CONTEXT`, `BLOCKED`, `DONE_WITH_CONCERNS`, and
`Verdict: Needs context`. Follow its
[Scheduling](~/.agents/references/orchestration.md#scheduling) and
[Recovery](~/.agents/references/orchestration.md#recovery) rules.

## Process

1. **Plan** — Use the latest `## Plan` block in this conversation when it
   is for this task. Else use the
   [plan file](~/.agents/references/orchestration.md#plan-file) for this task.
   Do not invoke `my-plan`. Do not re-explore when that
   plan is usable. If owned paths or `file:line` findings no longer match
   the tree, re-map only those parts with `_my-explorer` lanes per
   [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out).
   When no such plan exists, first reuse what this conversation already found,
   such as in the ticket's triage. Dispatch `_my-explorer` lanes per that
   fan-out only for what is still unmapped: target code, callers, or test
   seams. Dispatch none when nothing is. Resolve only
   high-importance, high-rework decisions with the user. When no user can
   answer, follow
   [Unattended run](~/.agents/references/orchestration.md#unattended-run).
   Then write the compact task list
   (`ID | goal | depends | owned paths | test seams`)
   from the plan, or from the explorer output. Cut the tasks per
   [Task shape](~/.agents/references/orchestration.md#task-shape), and add the
   [check mode](~/.agents/references/orchestration.md#check-mode) and the test
   commands.
2. **Approve** — Show that task list. Get go-ahead before product edits. Do
   not wait for it when one of these is true:
   - The user asked to build after a `## Plan` block for this task.
   - The user said to implement directly.
   - `my-pickup-ticket` runs the build.
   - No user can answer.

   Ask again when a goal or a decision changed since the plan. If no user can
   answer then, stop and report the change per
   [Unattended run](~/.agents/references/orchestration.md#unattended-run).
   Commit each completed task. Follow
   [my-commit](~/.agents/skills/my-commit/SKILL.md) and
   [task-commit](~/.agents/references/orchestration.md#task-commit).
   Do not ask before you commit.
3. **Worktree** — Make the session's
   [worktree](~/.agents/AGENTS.md#worktree) and work there from now on. Note
   pre-existing changes. Follow
   [tests-pass](~/.agents/references/orchestration.md#tests-pass). When the
   [plan file](~/.agents/references/orchestration.md#plan-file) is in the common
   Git directory, move it into the worktree's Git directory.
4. **Implement** — Dispatch one `_my-implementer` for each task that is
   [unlocked](~/.agents/references/orchestration.md#unlock), all together,
   under [Scheduling](~/.agents/references/orchestration.md#scheduling).
5. **Freeze** — When a task's writer stops, freeze its diff to a
   [diff file](~/.agents/references/orchestration.md#review-brief).
   In `per-task` mode, get its `targeted tests` result per
   [tests-reuse](~/.agents/references/orchestration.md#tests-reuse). In
   `batch` mode, follow
   [batch-check](~/.agents/references/orchestration.md#batch-check), and
   [failing-proof](~/.agents/references/orchestration.md#failing-proof) for a
   bug fix.
6. **Review** — As soon as a task is frozen, dispatch a fresh
   `_my-reviewer` once for its diff. Do not wait for other tasks or for a
   `batch check`. Review every task in this loop. Then follow
   [review-pass](~/.agents/references/orchestration.md#review-pass).
7. **Commit** — Follow
   [task-commit](~/.agents/references/orchestration.md#task-commit)
   as soon as the task is completed. Do not wait for the other tasks, unless
   they compile only with it.
8. **Final review** — Skip this step when the build has one task, or when no
   task uses an interface that another task adds or changes. Otherwise
   dispatch a fresh reviewer on the full range (base is the commit before the
   first task). Limit it to how the tasks fit together: the shared interfaces
   and their callers. Each diff already had its own review. Report its Minor
   findings. Do not fix them. A fix from this pass is a new task. Run steps 4 to 7 for it. Do not repeat this step.
9. **Full tests** — Run `git fetch origin` and bring in the newest base per
   [sync-base](~/.agents/skills/my-pr/SKILL.md#sync-base). On a conflict that
   needs new logic:
   - Abort the rebase or merge. Then run `git merge --no-commit <base>`. When
     it applies cleanly, commit it with a `chore:` message. No task is
     necessary.
   - Else make the resolution of the conflicted paths a new task. Run steps 4
     to 7 for it. Only the `coordinator` runs Git commands that change state.
   - In step 5, run `git add -N` on each new file. Freeze every conflicted path
     and every path in `Files:` as two diffs: `git diff HEAD -- <paths>` and
     `git diff MERGE_HEAD -- <paths>`. The reviewer reviews the resolution, not
     the whole base.
   - In step 7, stage every conflicted path and every path in `Files:`. Use
     `git rm` for a chosen deletion. Then commit the merge with a `chore:`
     message. Include all that the merge staged.
   - On a second conflict that needs new logic, abort, stop the build, and
     report it.

   Then follow
   [full-suite](~/.agents/references/orchestration.md#full-suite). That run is
   also the check run that sync-base asks for. It comes last, so that it runs
   once on the final code.
10. **Pull request** — Collect the open defects per
    [Report back](#report-back). Then run
    [my-pr](~/.agents/skills/my-pr/SKILL.md), and pass it those defects, the
    reviewer verdicts, and the check results. It opens or updates the pull
    request. Do not ask.

## Dispatch

- `_my-explorer`: task text, global constraints, and its scoped question
  (target code, callers, or test seams).
- `_my-implementer`: task requirements (goal and decisions), test seams,
  global constraints, approval status, relevant findings, owned paths,
  the `check mode` and test command, resource limits, and notice that peers
  exist.
- `_my-reviewer`: pass the
  [review brief](~/.agents/references/orchestration.md#review-brief).

## Rules

- Right-size tasks; one small deliverable may stay one task.
- Keep going between tasks until all are `completed` or one blocks.

## Report back

Give the pull request URL and the check results. Then list each open defect:
a real defect or risk that the build leaves unfixed, in or outside the task.
Take them from unfixed findings, concerns, and your own notes. For each one,
give `file:line` and what can go wrong. Put them in this order:

1. Data integrity: lost, corrupted, duplicated, stale, or exposed data.
2. User-facing behavior: a wrong result, a failed or confusing action, or a
   misleading message.
3. Other defects, such as a crash or a resource leak.

Do not stop at the list. Offer to file issues for the most important ones,
above all from groups 1 and 2. Name them, so that the user can answer with one
yes. Do not offer an issue for a nit or a `clean code` finding. File only after
the user says yes. When no user can answer, only list them.

File each issue with `gh issue create`. On a GitLab remote, use
`glab issue create`. Follow the
[public-repo rule](~/.agents/skills/my-pr/SKILL.md#public-security).
