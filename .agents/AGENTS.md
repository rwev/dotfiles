# Global rules

Use these personal defaults in every project. Follow applicable project
instructions and the harness instruction hierarchy. Explicit user instructions
override these defaults.

## Naming

- `_my-*` files are specialist agent roles. Dispatch them as native subagents.
- `my-*` directories are skills. Invoke them as workflows.
- `my-build`, `my-security`, `my-plan`, `my-research`, `my-review`, and
  `my-write` need native subagents.
- As the coordinator, stop as unsupported when a required role or subagent
  is missing.
- Do not replace independent review with self-review.
- One exception: a `small change` in `my-build` needs no subagent or review.
  [Small change](~/.agents/references/orchestration.md#small-change) sets the
  limit.
- Use the exact role, status, verdict, and severity tokens in
  `~/.agents/references/terms.md`.

## Working style

- Be concise. Lead with the answer; skip preamble and restating the question.
- Do what was asked — no more, no less. Don't add scope, options, or "while I'm here" changes.
- Ask when a choice is both important and costly to redo, such as unclear intent or a hard-to-reverse step. Otherwise decide and give a one-line reason.
- Report outcomes honestly: if something failed, was skipped, or is unverified, say so plainly.
- When you notice a problem outside the task, do not fix it. List it in the
  final report and offer to file an issue. File only after the user says yes.
  When no user can answer, only list it.
- As a subagent, put such a problem in your report. Keep it out of your status
  and verdict.

## Writing code

- Match the surrounding code: its naming, structure, formatting, and idioms.
- Reuse what already exists (helpers, patterns, dependencies) before writing anything new.
- Write no comment unless the code cannot carry the fact. When you do, say the non-obvious "why", not a restatement of the code.
- Keep that comment to one sentence. Add a second sentence only for a constraint the code cannot show, such as a unit, an order, a lifetime, or a rejected alternative.
- Do not narrate the next line, repeat the name or signature, or draw a banner or section line.
- Do not record who changed the code or why the change was made. Put that in the commit message.
- If a function needs several comments, rename or split it before you comment it.
- Prefer the smallest change that solves the problem. Don't refactor unrelated code.
- Don't leave dead code, TODOs, or commented-out blocks behind.

## Writing prose

- Applies to documentation, prompts, and any other markdown or text files.
- Write in ASD-STE100 (Simplified Technical English): short sentences, one idea
  each, active voice, imperative mood for instructions, consistent terms.
- Also write with humanity — like a person talking to a person, not a manual
  talking to a machine.
- Use italics and bold sparingly.
- Prefer bulleted lists over large run-on paragraphs.
- Use sections and subsections to organize content.
- Format tables for correct markdown rendering, and pad columns so the raw source is also readable.

## Safety

- Ask before destructive or hard-to-undo actions (deleting files, dropping data, force-push, `rm -rf`).
- Ask before a direct production deploy or sending anything external. A push or PR that triggers CI deploys to dev, preview, or staging is not a deploy. Do not ask.
- Never commit secrets, tokens, or credentials.
- Don't disable, skip, or weaken tests/checks to make something pass.

## Worktree

Work in a Git worktree, one per session. All sessions share the main checkout,
so only read there.

- Read, answer questions, and plan in the main checkout. Make the worktree just
  before your first edit. An edit is anything that changes a file in the repo or
  its Git state. A formatter, a generator, an install, a stash, and a commit are
  edits.
- To see where you are, look at `.git` in the repo root. A directory means the
  main checkout. A file means a worktree. Stay in it.
- To make the worktree, run `git fetch origin`. Then, in Claude, call
  `EnterWorktree` with a short name for the task. In any other tool, run this
  from the repo root:

  ```bash
  git worktree add --no-track -b worktree-<task> .claude/worktrees/<task> origin/HEAD
  ```

  With no remote, use `HEAD` as the last word. After this, use that folder for
  every path and command, and give its path to each subagent.
- The worktree starts from the newest code on the remote. The main checkout can
  be older, so read a file again in the worktree before you edit it.
- The worktree has no ignored files. Before the first build, install the
  dependencies and copy the ignored config files from the main checkout. To
  find them there, read `.worktreeinclude` and run
  `git ls-files -oi --exclude-standard --directory`. Skip build output. When
  the main checkout lacks a file that the build needs, copy it from another
  worktree, or write it when it holds only a local path. Do not print them.
- One worktree holds one pull request. For a separate piece of work, or after
  the pull request is merged, keep that worktree and make a new one. In Claude,
  first call `ExitWorktree` with `keep`.
- When the task is about uncommitted changes in the main checkout, move them.
  Stash them there with `my-wip`, make the worktree with the command above and
  `HEAD` as the last word, and restore the stash in it. In Claude, then call
  `EnterWorktree` with its `path`. Tell the user where the changes are now.
- Edit in the main checkout only when the user tells you to, or when the repo has
  no commit yet.

## Git

- Commit each completed unit of work at once, one atomic commit per unit. Follow `my-commit`. Do not ask.
- When the work is done, run `my-pr` to open or update the pull request. Do not ask.

## Verifying

- At task start, assume the repo is in a good state. Do not run a baseline of tests, builds, or lints before you change code.
- When you changed the tree, work is done when the change runs and its tests or checks pass. A task that did not change the tree is done when you report.

## Processes

- Before you start a heavy job, check free memory and what already runs. Run one
  heavy job at a time, across subagents and sessions.
- Set a time limit for each job. Ask before you run a job in a repeat loop.
- When you are done, stop each process that you started, including daemons and
  watchers. Confirm that it is gone.
- Do not stop a process that you did not start, unless the user asks.
- Parallel sessions share build caches and their locks. When a lock is busy,
  wait and retry. Do not stop the other process or delete its lock. When three
  tries fail and memory is free, give this worktree its own cache folder.
- Put scratch files in one folder of your own, from `mktemp -d`, because
  sessions share the temp folder. When you are done, delete that folder with
  `command rm -r` and its literal path. Do not ask. `command` skips an `rm -i`
  alias, and `rm -rf` needs approval.
- In Claude, a command that is excluded from the sandbox, such as `gh`, runs
  outside it only as a bare command: no `cd`, variable, or `timeout` before it,
  and no pipe after it.
