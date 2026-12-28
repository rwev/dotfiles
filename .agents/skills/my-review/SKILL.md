---
name: my-review
description: >-
  Review a diff for correctness, regressions, test coverage, and clean code.
  TRIGGER — invoke whenever the user wants a review of the
  current diff or a named range (e.g. "review this", "code review",
  "check this for bugs"). SKIP for security-only audits — use
  my-security; this is not a security audit.
compatibility: Requires native subagents and the _my-reviewer role.
---

Before reviewing, check native subagents and `_my-reviewer`. If either is
missing, report
`Unsupported: my-review requires native subagents and its reviewer role`
and stop. Do not substitute inline review or self-review.

Target: the working-tree diff (`git diff` plus staged), or a `base..head`
range the user named. Take a range diff from the merge base
(`git diff base...head`), so base work does not show as reverted.

Dispatch fresh `_my-reviewer` lane(s) per
[Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out).

## Process

1. Check the base yourself, because a reviewer may have no shell. `<head>` is
   the range head, or `HEAD` for a working-tree review. Run `git fetch origin`,
   then `git rev-list --count <head>..origin/HEAD`. Name the files under review
   that the base also changed (`git diff --name-only <head>...origin/HEAD`). A
   failed fetch leaves a stale count, and the count still exits 0.
2. Check CI per [CI status](~/.agents/skills/my-pr/SKILL.md#ci-status). For a
   range, name its branch in `gh pr view` and `gh pr checks`. Count the result
   only when the PR head (`gh pr view --json headRefOid`) is `<head>`.
   In steps 1 and 2, with no remote, no PR, or a failed fetch, say so and
   continue.
3. Split a broad diff into lanes by cohesive module cluster, within the
   `my-review` lane cap in
   [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out).
4. Give each lane the
   [review brief](~/.agents/references/orchestration.md#review-brief),
   plus what changed and why, the paths in that lane's scope, and any CI
   failure.
5. Merge findings per
   [lane merge](~/.agents/references/orchestration.md#lane-merge).
6. Relay findings (`file:line`, description, severity), final verdict, how
   far the branch is behind, and the CI result. Wait for explicit go-ahead
   before editing anything.
