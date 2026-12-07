# Orchestration

Use these rules from `my-plan`, `my-build`, and related skills.

## Build loop detail

- Before dispatch: confirm branch and note a dirty tree. Assume tests pass at
  workflow start. Do not run a baseline.
- On `NEEDS_CONTEXT`: resolve low-stakes questions yourself. Ask only when
  importance and rework cost are both high.
- On `BLOCKED`: stop and report the technical failure.
- On `DONE_WITH_CONCERNS`: read the concerns. Resolve them, or send them to
  review as findings.
- On reviewer `Verdict: Needs context`: supply the missing context, then
  resume the same agent.
- Freeze a task's diff when its writer stops. Review only that frozen diff.
- <a id="review-pass"></a>Run one reviewer pass per task. On `Needs fixes`,
  send the Critical/Important findings to the same implementer once. Run
  the task's targeted tests again after that fix pass. Do not re-review. If the tests
  fail, stop and report. When no Critical or Important finding exists,
  skip the fix pass.
- <a id="fix-cap"></a>After two failed fix attempts on the same finding,
  ask. Do not retry silently.
- Mark a task completed only after the review pass and its fix pass are
  done and its targeted tests pass.
- <a id="task-commit"></a>Only the `coordinator` commits, and only when
  the skill that owns the loop authorizes commits. When a task is
  completed, follow
  [my-commit](~/.agents/skills/my-commit/SKILL.md) for that task alone.
  Stage only its `Files:`. Commit it before you commit another task.

## Scheduling

- Keep small tasks on one agent. Parallelize only distinct, independent work.
- Before dispatch, know each task ID, goal, dependencies, real write paths
  (including generated files and fixtures), read dependencies, and shared
  resources. Include Git index/HEAD, lockfiles, caches/build dirs, databases,
  services, or ports when relevant.
- <a id="shared-resources"></a>Start only dependency-ready tasks. Prove no
  write/write or write/read conflicts or overlapping mutable resource use.
  Otherwise serialize.
  Unresolved ownership or unapproved dependencies also require serialization.
- Give each agent its ownership limits. Say it is not alone and must not
  overwrite or revert peer changes. Reassign expanded scope only after the
  prior claimant stops. Hold claims until agents and tool writers stop.
- Disjoint tasks may share a tree. Do not create worktrees or change native
  settings automatically. Subagents must not stage, commit, checkout, branch,
  reset, or stash.
- Scope task diffs to owned product paths and supplied context, not peer work.
- Tests can write resources. Parallel targeted tests need safe inputs and
  resources, or isolation. A targeted test covers the code a task touched.
  When none can be identified, the task runs none and relies on the full
  run. The coordinator runs the full suite once, serially, after all tasks
  join. Do not skip checks.
- Start a review when its task's writer stops. Do not wait for other tasks.
  Unlock a dependent only after its dependencies' review pass and fix pass
  are done and their targeted tests pass. Apply the same claims and test
  run to the fix pass. Never overlap a review with writers on its evidence.

## Parallel fan-out

- Only the coordinator spawns subagents. Subagents never invoke `my-*` skills
  or spawn nested agents.
- Parallelize all independent work. Do not limit the number of agents. Use
  one lane when no independent work exists. Stay inline only when that skill
  says the role is optional. A skill that stops as unsupported still stops.
- Split into non-overlapping lanes: distinct questions, hypotheses, file
  clusters (pair source with its tests), or audit categories. Start lanes
  together and do not repeat an investigation.
- Give each lane the overall goal, full target list, its narrow scope, and
  the global constraints. The brief is the whole context. Do not pass the
  parent chat.
- <a id="review-brief"></a>For `_my-reviewer` and `_my-security-reviewer`, include
  task requirements, global constraints, the task baseline, test results, and
  the path to a diff file. Write the full scoped diff, with untracked product
  files, to a temp file such as `/tmp/<task>.patch`. Do not paste the diff
  into the brief. Delete the file when the pass ends. For the reviewer,
  also include test seams, pre-existing changes to ignore, owned paths, and
  `Files:`. A commit range may label the diff. It does not replace the diff
  file or the test output. A standalone `my-review` or `my-security` run sends test results
  only when available.
- On `NEEDS_CONTEXT` or `Verdict: Needs context`, supply the missing context,
  then resume that same lane under [Recovery](#recovery). After an
  interruption, resume that same lane under Recovery too.
- Read-only roles (`_my-explorer`, `_my-reviewer`, `_my-security-reviewer`)
  may share common immutable sources over stable evidence. Prompt rules do
  not replace the harness sandbox. Parallel `_my-implementer` writers must
  follow [Scheduling](#scheduling) for disjoint paths and resources.
- <a id="lane-merge"></a>Merge inside one role. Resume any context lane first.
  Deduplicate by `file:line` and issue, check cross-boundary interfaces across
  clusters, and resolve or flag contradictions. Take the strictest verdict on
  that role's scale in [Verdicts](~/.agents/references/terms.md#verdicts). If
  the resumed lane still lacks context, the wave verdict is `Needs context`.

## Recovery

- After an interruption or a context gap, resume the same native agent
  (explorer, implementer, or reviewer). Do this also when no state is on disk.
- Resume the same implementer for the fix pass.
- Resume a reviewer only for an interrupted pass of the same
  diff. Use a fresh independent agent for a new round or a changed diff.
- Replace an agent only when native resume is not available and the prior
  writer cannot still write. A continuing usage or quota error does not prove
  that resume is not available. If you cannot establish this, stop and report
  the blocker.
- Recover running or unknown agents before new dispatch.
- Examine an interrupted operation's unknown outcome before you replay it.
  A planned next action is not evidence of success.
