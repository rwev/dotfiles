# Orchestration

Use these rules from `my-plan`, `my-build`, and related skills.

## Small change

A `small change` skips the build loop. A task is one only when every line
holds:

- The target is known, and no decision is open.
- It changes at most 30 lines in at most two files. Tests do not count.
  Docs-only work has no line or file limit. Text that an agent or a program
  follows, such as a prompt or a skill, is not docs-only.
- It does not touch a public interface, stored data or its format, auth,
  permissions, secrets, dependencies, CI, deploy config, or concurrency.
- A check can show that it works: a test that covers the changed behavior, or
  a command for docs and config.
- The user did not ask for a review or the full loop.

When you are not sure that a line holds, it does not. Do not split a larger
task to make it fit.

For a `small change`, the `coordinator` does the work and dispatches no
subagent:

1. Make the session's [worktree](~/.agents/AGENTS.md#worktree). Follow
   [tests-pass](#tests-pass). When behavior changes, write or update the test
   first and see it fail.
2. Make the change. Run that check, then the full suite once. For docs-only
   work, the check is the changed links and commands. Skip the full suite when
   no test reads those docs.
3. Commit with [my-commit](~/.agents/skills/my-commit/SKILL.md), then run
   [my-pr](~/.agents/skills/my-pr/SKILL.md).
4. Say "Small change: no independent review" in the final report. The
   [review line](~/.agents/skills/my-pr/SKILL.md#review-line) of the pull request
   body covers this. Handle open defects per
   [Report back](~/.agents/skills/my-build/SKILL.md#report-back).

Leave this path when a line stops holding, or when the check or the full
suite still fails after one fix. Then run the build loop from its first step,
and pass on what you changed so far.

## Unattended run

Use these rules when you have a question and no user can answer, such as in a
headless run.

- Decide a minor question yourself. Record it as an assumption in the plan, or
  else in the final report and the pull request body. Continue.
- An important question has high importance and high rework cost. Do not guess
  and do not wait. Finish the research that does not depend on it, then stop
  before you build.
- Do not wait for an approval of work, such as of an outline. Continue, and
  report what nobody approved. This does not permit an action that needs a yes,
  such as a destructive one, and does not override a rule that says to stop.
- End the final message with the questions. Put findings and risks before
  them.
- Write each question so that a reader who sees only the questions can decide.
  Give its context, its options with their trade-offs, and your recommendation.

When the answers arrive, continue from the step that stopped.

## Task shape

Cut the work so that most tasks can start together.

- Split by owned paths. When two tasks must write the same file, merge them.
- Give all edits to a shared file, such as a registry, an export list, or a
  lockfile, to one task.
- Write each interface that two tasks share in the plan's decisions, with its
  exact names and types. Then both sides can be written together.
- Add a dependency only when a task cannot be written or checked without the
  other task's code. A preferred order is not a dependency.
- When the tasks form a chain, cut them again. Keep a chain only when each link
  is a real dependency.
- Do not split for its own sake. Each task costs a writer and a reviewer, so
  merge a tiny task into the one that needs it.

## Checks

A test run or a compile is often the slowest step. Do not repeat one that can
tell you nothing new.

- <a id="check-mode"></a>Pick one `check mode` for the build:
  - `per-task`: each implementer runs its own `targeted tests`. Use it when
    these runs are quick, and parallel runs cannot block or break each other.
    Use it also for a task that runs alone, such as a one-task build or a
    late fix.
  - `batch`: implementers run no test and no compile. Use it when the tests
    compile code that peers are changing, share a build directory or another
    resource, or are heavy. Implementers skip the failing-first run. The
    implementer writes the tests first and says why they fail. The reviewer
    checks it by reading.
- <a id="batch-check"></a>In `batch` mode, the `coordinator` runs a
  `batch check`: one command with the `targeted tests` of every task that
  changed since the last one. Run it when no writer is running, because
  half-written code breaks the compile for all.
  - Give each failure to the task that owns it, in the same fix pass as its
    review findings.
  - Fixed tasks join the next `batch check`. Do not run one per fix.
  - When a task fails its second `batch check`, give it one more fix pass. When
    it fails a third, stop and report.
  - <a id="failing-proof"></a>For a bug fix, prove once that the new tests catch
    the bug. Do it when the first `batch check` passes, no writer runs, and no
    task of that check is committed. Save `git diff --binary <baseline>` of the
    product paths, with new files added by `git add -N`, to a file in the
    worktree's Git directory. The baseline is the commit before the first task.
    Undo the patch with `git apply -R`, and run the new tests. They must fail.
    Apply the patch again, and confirm that the diff is the same as before. One
    run covers all tasks. Skip it when the tests cannot compile without the fix.
    Send a test that still passes to its task's fix pass.
- Do not run a separate build, typecheck, or lint for a task. The
  [full suite](#full-suite) covers them.

## Build loop detail

- Before you dispatch a writer: make the session's
  [worktree](~/.agents/AGENTS.md#worktree) and note a dirty tree.
- <a id="tests-pass"></a>Assume tests pass at workflow start. Do not run a
  baseline.
- On `NEEDS_CONTEXT`: resolve low-stakes questions yourself. Ask only when
  importance and rework cost are both high.
- On `BLOCKED`: stop and report the technical failure.
- On `DONE_WITH_CONCERNS`: read the concerns. Resolve them. After the fix
  pass, report them in the final summary.
- On reviewer `Verdict: Needs context`: supply the missing context, then
  resume the same agent.
- Freeze a task's diff to a diff file when its writer stops. Review only
  that frozen diff. See [review brief](#review-brief).
- <a id="tests-reuse"></a>In `per-task` mode, when a writer stops, use its
  `Tests:` line as the `targeted tests` result if no path in its `Files:`
  changed after it stopped. Otherwise run the `targeted tests` once. In either
  mode, keep the earlier result when a fix pass changed only comments or docs.
- <a id="review-pass"></a>Run one reviewer pass per task. Send these findings
  to the same implementer once:
  - Each Critical and Important finding, on `Needs fixes`.
  - Each Minor finding that names a real defect, needs only a few lines in the
    owned paths, and changes no interface. Do this on an `Approved` report too.

  Report the other Minor findings. Get the `targeted tests` result for that
  fix pass per [tests-reuse](#tests-reuse), or from the next
  [batch check](#batch-check). Do not re-review. Have the implementer undo a
  Minor fix that breaks a test, and report that finding. Such a failure does
  not stop the build and does not count toward the `batch check` failure limit.
  If other tests fail in `per-task` mode, stop and report.
  When there is no finding to send and no test failure, skip the fix pass.
- <a id="completed"></a>A task is `completed` when its review pass and its
  fix pass are done and its `targeted tests` pass.
- <a id="task-commit"></a>Only the `coordinator` commits. When a task is
  `completed`, follow
  [my-commit](~/.agents/skills/my-commit/SKILL.md) for that task alone.
  Stage the paths in the `Files:` of the implementer and of each fix pass.
  Commit it before you commit another task. Commit a task after the
  tasks that it depends on. When tasks compile only together, such as when a
  signature change spans them, make one commit after all of them are
  `completed`. Name each task in the message.
- <a id="full-suite"></a>After all tasks are `completed` and the final review
  is done, run the full suite once: all tests, plus the project's build,
  typecheck, and lint when the tests do not cover them. When the last
  `targeted tests` run already did all of this on the same tree, use that
  result. When a test fails that the change cannot affect, run it once more
  alone. If it passes, report it as flaky and continue. If the full suite
  fails, dispatch one new fix task through implement,
  [review-pass](#review-pass), and `targeted tests`, then run the full suite
  once more. If it still fails, stop and report. Do not start another fix
  task.

## Scheduling

- Parallelize only distinct, independent work.
- Dispatch every task that can start in one message. When a task unlocks
  others, dispatch them at once. Do not wait for the rest of the group.
- Do ready work first. When none is left, wait once with the harness's own wait
  or completion notice. Do not poll or sleep. Do not take a turn only to report
  that you wait, except to end the turn for a background agent, as below.
  - When nothing else is ready, dispatch in the foreground.
  - A resumed agent can run only in the background in some harnesses. Without a
    blocking wait tool, end the turn with one line that names the agent. The
    completion notice starts the next turn, also in an unattended run. This does
    not end the work.
  - Do not wait on a marker file or in a timed loop. Only in a harness that
    sends no notice, wait with one command that has a time limit.
- Before dispatch, know each task ID, goal, dependencies, real write paths
  (including generated files and fixtures), read dependencies, and shared
  resources. Include Git index/HEAD, lockfiles, caches/build dirs, databases,
  services, or ports when relevant.
- <a id="unlock"></a>Start a dependent when the writers of its dependencies
  have stopped and their `targeted tests` pass. Do not wait for their reviews
  or commits.
  - When the dependent writes a path that a dependency owns, wait until that
    dependency is `completed`.
  - When a fix pass changes an interface that a started dependent uses, resume
    the dependent with that change when it stops. Review it after that.
  - A dependent may read a dependency's files during that fix pass. When its
    tests fail in those files, run them again after the fix pass stops.
- <a id="shared-resources"></a>Start a task only when it is
  [unlocked](#unlock). Prove no write/write or write/read conflicts or
  overlapping mutable resource use, except the reads that [unlock](#unlock)
  allows. Otherwise serialize.
  Unresolved ownership or unapproved dependencies also require serialization.
- Give each agent its ownership limits. Say it is not alone and must not
  overwrite or revert peer changes. Reassign expanded scope only after the
  prior claimant stops. Hold claims until agents and tool writers stop.
- All tasks and subagents share the session's worktree. Do not make one per task
  or per subagent, except a [ticket worker](#ticket-worker): it makes its own,
  and its subagents share that one. Give each agent its path, and set it as the
  working directory when the tool has that option. Do not change native settings
  automatically.
- Subagents must not run a Git command that changes state, such as add, commit,
  checkout, reset, or stash, except a [ticket worker](#ticket-worker).
- Scope task diffs to owned product paths and supplied context, not peer work.
- Tests can write resources. Parallel `targeted tests` need safe inputs and
  resources, or isolation. Without them, use `batch` mode. When no
  `targeted tests` can be identified, the task runs none and relies on the
  full suite. The `targeted tests` result goes in the review brief. In `batch`
  mode, write "deferred" and the implementer's reason there instead. The
  coordinator runs the
  [full suite](#full-suite) serially. Do not skip checks.
- Start a review when its task's writer stops. Do not wait for other tasks or
  for a `batch check`. Apply the same claims to the fix pass. Never overlap a
  review with writers on its evidence.

## Parallel fan-out

- Only the coordinator spawns subagents. Subagents never invoke `my-*` skills
  or spawn nested agents.
  - <a id="ticket-worker"></a>One exception: `my-sweep` dispatches a
    `ticket worker` for each issue. It is the `coordinator` of that issue: it
    runs `my-pickup-ticket` and the skills of its route in its own worktree,
    and starts their roles. Those roles follow every rule here. No other skill
    may do this.
- Parallelize all independent work. Do not limit the number of agents. Use
  one lane when no independent work exists. Stay inline only when that skill
  says the role is optional. A skill that stops as unsupported still stops.
- Three caps are the only exceptions to that agent limit rule:
  - `_my-explorer` lanes. In `my-research`, `my-plan`, and `my-build`, use one
    lane for a localized change or a small repo. Add a lane only for a separate
    area or for web research. `my-research`, `my-plan`, and `my-sweep` start at
    most four in one wave. Merge related scopes to fit.
  - `my-review` uses one lane by default and at most three. Split by files,
    never by checklist. Give each changed file to exactly one lane, and pair
    source with its tests.
  - `_my-checker` lanes: see
    [checker batch](~/.agents/references/terms.md#checker-batch).
- Split into non-overlapping lanes: distinct questions, hypotheses, file
  clusters (pair source with its tests), or audit categories. Start lanes
  together and do not repeat an investigation.
- Give each lane the overall goal, its narrow scope with the paths in it,
  and the global constraints that bind that scope. Never paste or attach
  another lane's diff or file contents. The brief is the whole
  context. Do not pass the parent chat.
- <a id="review-brief"></a>For `_my-reviewer` and `_my-security-reviewer`, include
  task requirements, global constraints, the task baseline, test results, and
  the path to a diff file, when they exist. Write the full scoped diff, with
  untracked product files, to a temp file in this worktree's own Git directory,
  such as `$(git rev-parse --git-dir)/<task>.patch`. Do not paste the diff
  into the brief. With several lanes, write one diff file per lane with only
  that lane's paths. Delete the file when the pass ends. For the reviewer, also
  include test seams, pre-existing changes to ignore, owned paths, and
  `Files:`, when they exist. A commit range may label the diff. It does not
  replace the diff file or the test output. Write a diff range in the brief with
  three dots (`<base>...HEAD`), because other sessions move the base. Tell the
  reviewer to do the same. A reviewer reads `git log` only when the brief has no
  diff file. A standalone `my-review` or `my-security` run sends test results
  only when available.
- <a id="plan-file"></a>Save a final `## Plan` block with the shell to
  `$(git rev-parse --git-dir)/<task>.plan.md`. `<task>` is the ticket ID, else
  a short task name, not a task ID such as `T1`. Git cannot commit it there,
  and the save is not an edit, so it needs no worktree. With no Git repo, or in
  an unattended run with open questions, save nothing. To find it, search
  `*.plan.md` there, then in `$(git rev-parse --git-common-dir)`. Use the file
  whose `Task:` line matches the task, unless its tasks are done.
- On `NEEDS_CONTEXT` or `Verdict: Needs context`, supply the missing context,
  then resume that same lane under [Recovery](#recovery). After an
  interruption, resume that same lane under Recovery too.
- Read-only roles (`_my-explorer`, `_my-reviewer`, `_my-security-reviewer`)
  may share common immutable sources over stable evidence. Prompt rules do
  not replace the harness sandbox. Parallel `_my-implementer` writers must
  follow [Scheduling](#scheduling) for disjoint paths and resources.
- <a id="lane-merge"></a>Merge inside one role. Resume any context lane first.
  Deduplicate by `file:line` and issue, then check cross-boundary interfaces
  across clusters yourself, since no lane sees another lane's paths. Resolve
  or flag contradictions. Take the strictest verdict on
  that role's scale in [Verdicts](~/.agents/references/terms.md#verdicts). If
  the resumed lane still lacks context, the wave verdict is `Needs context`.

## Recovery

- After an interruption or a context gap, resume the same native agent
  (explorer, implementer, or reviewer). Do this also when no state is on disk.
- Some harnesses stop a read-only lane at a turn limit, and then it returns no
  report. Resume that lane once. Tell it to report what it has and to read nothing more.
  When you cannot resume it, or it still returns no report, list its scope as
  unchecked.
- Resume the same implementer or drafter for the fix pass.
- <a id="no-resume"></a>When the harness has no resume, dispatch a fresh agent of
  the same role with the prior report, the paths it wrote, and the findings to apply.
- Resume a reviewer only for an interrupted pass of the same
  diff. Use a fresh independent agent for a changed diff.
- Replace an agent only when native resume is not available and the prior
  writer cannot still write. A continuing usage or quota error does not prove
  that resume is not available. If you cannot establish this, stop and report
  the blocker.
- Recover running or unknown agents before new dispatch.
- Examine an interrupted operation's unknown outcome before you replay it.
  A planned next action is not evidence of success.

## Document loop

- <a id="edit-pass"></a>Run each pass once per chunk, in this order:
  `_my-editor`, then `_my-checker` lanes. After a pass, resume the chunk's
  `_my-drafter` once with its findings: the editor's Critical and
  Important findings, or each `Ungrounded` claim. Skip the fix pass when the
  pass has none. Do not re-run a pass.
- Start a chunk's passes when its drafter stops. Do not wait for other
  chunks.
- A checker lane gives a verdict per claim. Do not merge verdicts.
- Run the whole-document `_my-editor` pass only for a `long piece` with more
  than one chunk. A fix from that pass is a new chunk. Run its passes once.
