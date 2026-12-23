---
name: my-wip
description: >-
  Checkpoint current work-in-progress with a labeled stash. TRIGGER —
  invoke whenever the user wants to save or checkpoint in-progress work
  without committing it (e.g. "save my progress", "stash this for now",
  "let me park this and start something else").
---

Save the current work as a checkpoint I can return to.

## Process

1. Show `git status` so I can see what's in play. If the tree is clean,
   say so and stop — there's nothing to checkpoint.
2. Create a labeled stash that includes untracked files:
   `git stash push --include-untracked -m "wip: <label>"` — use a label the user gave,
   otherwise a short summary of what's changed.
3. Confirm the stash was created and remind me how to restore it: find its
   label in `git stash list`, then run `git stash pop 'stash@{<n>}'` with its
   number.

## Rules

This is a safe checkpoint, not a discard — never use `git checkout`/`reset --hard` or
otherwise throw away changes here.

All worktrees of a repo share one stash list. A `git stash pop` with no number can
take the work of another agent.
