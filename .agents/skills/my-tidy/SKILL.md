---
name: my-tidy
description: >-
  Clean up the current diff without changing behavior.
  TRIGGER — invoke whenever the user wants the current diff cleaned up or
  polished before committing (e.g. "clean this up", "tidy the diff", "polish
  this before I commit"). SKIP for a logic or coverage review — use
  my-review. my-build already runs the reviewer's clean-code checks.
---

Clean up only the working-tree diff (`git diff` plus staged) without
changing behavior. Do not refactor unrelated code, change public APIs, or
alter logic.

## Process

1. Inspect the working-tree diff. Run the project's formatter/linter to
   establish a clean formatter state. Follow
   [tests-pass](~/.agents/references/orchestration.md#tests-pass).
2. When `_my-reviewer` is available, dispatch fresh `_my-reviewer` lane(s)
   per [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out)
   (split by disjoint file clusters when broad). Pass the
   [review brief](~/.agents/references/orchestration.md#review-brief),
   including the diff file. Limit the pass to the
   `clean code` list.
3. Apply Important and Minor `clean code` findings yourself, without changing
   logic or public APIs. For each Critical finding, repeat the finding and
   its smaller version, and wait before applying that hunk.
4. If subagents or `_my-reviewer` are unavailable, apply
   [Writing code](~/.agents/AGENTS.md#writing-code) and
   [Writing prose](~/.agents/AGENTS.md#writing-prose) to the diff directly.
5. Re-run the formatter/linter and tests to confirm behavior is unchanged,
   then summarize what changed, including every unapplied Critical finding.
