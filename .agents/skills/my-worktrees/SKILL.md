---
name: my-worktrees
description: >-
  List the worktrees of a repo and remove the finished ones. TRIGGER —
  invoke whenever the user wants to clean up after merged pull requests or
  asks which sessions still have work (e.g. "clean up the worktrees", "clean
  up after the merges", "which worktrees are left"). SKIP for a cleanup of
  the current diff — use my-tidy instead.
---

Remove each worktree whose pull request is merged, and each locked one whose
pull request is closed and whose session ended. Keep every worktree that holds
work.

## Process

1. Run `bash ~/.agents/skills/my-worktrees/clean.sh`. When the user asked only
   for a list, add `--dry-run`. The script prints one line per worktree.
2. When a line says `run again with --closed`, add that option and run the
   script again. Do not ask. Headless sessions leave their locks behind. The
   script removes a locked worktree only when its pull request is merged or
   closed and no Claude session is open in it.
3. Report what was removed. For each `kept` line, give the reason and the next
   step, such as a commit, a push, or a file to copy out.
4. A `kept branch <name>` line means that the branch, or its `branch.<name>`
   section in `.git/config`, is still there. Usually a
   Git lock caused this. Each sandboxed Claude command holds one while it runs,
   also your own. Wait until the other commands end. Then, outside the sandbox,
   run `git branch -D <name>` when the branch exists. When only the section is
   left, run `git config --remove-section branch.<name>`.

## Rules

- The trigger to run this skill is the permission to remove what the script
  removes. Do not ask first.
- Do not remove a `kept` worktree yourself, and do not use `--force`, unless the
  user names that worktree. Git deletes ignored files such as `.env` with no
  warning.
- Remove a stale `.git/config.lock` only after the user says so.
