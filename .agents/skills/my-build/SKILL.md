---
name: my-build
description: >-
  Break a task into a reviewed, subagent-executed build loop.
  TRIGGER — invoke whenever the user wants a non-trivial task actually
  implemented end-to-end, not just planned (e.g. "build X", "implement X",
  "add feature X", "let's get this done"). SKIP for read-only planning — use
  my-plan instead.
compatibility: Requires native subagents and _my-explorer, _my-implementer, _my-reviewer, and _my-enforcer roles.
---

Task: the thing the user just asked to have built.

Before building, check native subagents and `_my-explorer`,
`_my-implementer`, `_my-reviewer`, and `_my-enforcer`. If any are missing,
report `Unsupported: my-build requires native subagents and its explorer,
implementer, reviewer, and enforcer roles` and stop. Do not replace
delegation with sequential inline work or self-review.

Read [orchestration](~/.agents/references/orchestration.md) first. Follow
its [Build loop detail](~/.agents/references/orchestration.md#build-loop-detail)
for `NEEDS_CONTEXT`, `BLOCKED`, `DONE_WITH_CONCERNS`, and
`Verdict: Needs context`. Follow its
[Scheduling](~/.agents/references/orchestration.md#scheduling) and
[Recovery](~/.agents/references/orchestration.md#recovery) rules.

## Process

1. **Plan** — Use the latest `## Plan` block in this conversation when it
   is for this task. Do not invoke `my-plan`. Do not re-explore when that
   plan is usable. If owned paths or `file:line` findings no longer match
   the tree, re-map only those parts with `_my-explorer` lanes per
   [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out).
   When no such plan exists, dispatch `_my-explorer` lanes per that
   fan-out to map target code, callers, and test seams. Resolve only
   high-importance, high-rework decisions with the user. Then write the
   compact task list (`ID | goal | depends | owned paths | test seams`)
   from the plan, or from the explorer output.
2. **Approve** — Show that task list and get go-ahead before product edits.
   That go-ahead authorizes one commit for each completed task. Follow
   [my-commit](~/.agents/skills/my-commit/SKILL.md) and
   [task-commit](~/.agents/references/orchestration.md#task-commit).
   Do not ask again. A push or a pull request still needs its own ask.
3. **Check** — Confirm the branch and repo state. Note pre-existing
   changes and whether tests already pass.
4. **Implement** — Dispatch `_my-implementer` for dependency-ready
   tasks in dependency order under
   [Scheduling](~/.agents/references/orchestration.md#scheduling).
5. **Join** — Join the writers and freeze the task diff. Run the tests and
   shared checks.
6. **Review** — Dispatch a fresh `_my-reviewer` for each new or changed
   diff. Always review, even small tasks. Then follow
   [fix-cap](~/.agents/references/orchestration.md#fix-cap).
7. **Enforce** — After the reviewer approves, dispatch a fresh
   `_my-enforcer` on the task's frozen diff. Then follow
   [fix-cap](~/.agents/references/orchestration.md#fix-cap).
8. **Commit** — Follow
   [task-commit](~/.agents/references/orchestration.md#task-commit)
   as soon as the task is completed. Do not wait for the other tasks.
9. **Final review** — Once all tasks finish, review the full range over the
   union of task-owned paths (split via
   [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out)
   when broad). A fix from this pass is a new task. Run steps 4 to 8
   for it.
10. **Hand off** — Point me at `my-pr`. Do not push. Do not open the PR
    yourself.

## Dispatch

- `_my-explorer`: task text, global constraints, and its scoped question
  (target code, callers, or test seams).
- `_my-implementer`: task requirements (goal and decisions), test seams,
  global constraints, approval status, relevant findings, owned paths,
  resource limits, and notice that peers exist.
- `_my-reviewer` and `_my-enforcer`: pass the
  [review brief](~/.agents/references/orchestration.md#review-brief).

## Rules

- Right-size tasks; one small deliverable may stay one task.
- Keep going between tasks until all finish or one blocks.
