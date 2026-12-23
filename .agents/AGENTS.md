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

## Git

- Commit each completed unit of work at once, one atomic commit per unit. Follow `my-commit`. Do not ask.
- Do not commit to the default branch. Create a feature branch first.
- When the work is done, run `my-pr` to push the branch and open or update the PR. Do not ask.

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
