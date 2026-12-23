---
name: my-worktrees
description: >-
  List the worktrees of a repo and remove the finished ones. TRIGGER —
  invoke whenever the user wants to clean up after merged pull requests or
  asks which sessions still have work (e.g. "clean up the worktrees", "clean
  up after the merges", "which worktrees are left"). SKIP for a cleanup of
  the current diff — use my-tidy instead.
---

Remove each worktree whose pull request is merged. Keep every worktree that
holds work.

## Process

1. Run `bash ~/.agents/skills/my-worktrees/clean.sh`. When the user asked only
   for a list, add `--dry-run`. The script prints one line per worktree.
2. When a line says `locked`, ask the user once if those sessions are closed. If
   they are, run the script again with `--closed`.
3. Report what was removed. For each `kept` line, give the reason and the next
   step, such as a commit, a push, or a file to copy out.

## Rules

- The trigger to run this skill is the permission to remove what the script
  removes. Do not ask first.
- Do not remove a `kept` worktree yourself, and do not use `--force`, unless the
  user names that worktree. Git deletes ignored files such as `.env` with no
  warning.
