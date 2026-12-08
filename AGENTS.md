# AGENTS.md

Instructions for agents that edit this checkout. People start at
[README.md](README.md).

This repository installs a minimal zsh setup and a shared agent layer.
Thin adapters install that layer for Claude, OpenCode, Copilot, Grok, and Pi.

## Instruction files

Keep these files separate.

| File                | Role                                      |
| ------------------- | ----------------------------------------- |
| `AGENTS.md`         | How to work inside this checkout.         |
| `.agents/AGENTS.md` | Personal defaults for every project.      |

The installer inlines `.agents/AGENTS.md` into the generated instruction
file for each harness selected on that run. The default selection is Claude
and Grok. It leaves this file in the checkout. Persona placement is in the
README. Generated global instructions already load the personal defaults.
Leave those rules in `.agents/AGENTS.md`.

Leave this checkout without a root `CLAUDE.md`. Grok loads `AGENTS.md` and
`CLAUDE.md` from the same directory, and both occupy context.

Install flags, harness homes, and the specialist tool matrix live in the
README. Read them there when you change installer behavior.

## Commands

Run these from the checkout. Python 3.11 or newer runs the tests.
Installation uses Bash and jq.

```bash
bash install.sh --help
bash install.sh --agents-only --dry-run
for file in install.sh install/*.sh .grok/*.sh; do bash -n "$file"; done
zsh -n .zshrc
python3 -m unittest discover -s tests -v
python3 -m unittest tests.test_docs
```

`tests/test_docs.py` checks schemas and tokens in Markdown under `.agents/`
against `.agents/references/terms.md`. The same test checks anchors, links,
and skill-agent duplication. It does not lint this file.

Ask before a real install into `$HOME`. The suite uses isolated homes.
A dry run writes nothing.

## Where to edit

The human map is [File layout](README.md#file-layout). Edit these sources:

- Shared specialist bodies live in `.agents/agents/_my-*.md`. Each body
  has `name` and `description` only. Harness templates add frontmatter.
- Skills live in `.agents/skills/my-*/SKILL.md`. `my-ai-toolkit` stays in
  this repo. The installer does not link it into `$HOME`.
- Scheduling and tokens live in `.agents/references/orchestration.md` and
  `.agents/references/terms.md`.
- Installer code lives in `install.sh` and `install/`. Agent install
  logic lives in `install/agents.sh`.

Edit one source for each fact. Point at it from other files. When you
change toolkit docs, follow `.agents/skills/my-ai-toolkit/SKILL.md` and
use the tokens in `terms.md`.

## Workflow architecture

Skills and references own the loop. This section is the map. Follow the
linked files for the rules.

`my-build` is the implementation loop. The steps are in
`.agents/skills/my-build/SKILL.md`. This map uses that order:

1. **Plan.** Use the latest `## Plan` block in this conversation when it
   is for this task. Otherwise write the same compact task list after
   `_my-explorer`. `my-research` answers a question and stops. Start
   `my-plan` only when asked. The rule is in
   `.agents/skills/my-build/SKILL.md`.
2. **Approve.** Show the task list and wait. That go-ahead authorizes
   one commit per `completed` task. The rule is in
   `.agents/skills/my-build/SKILL.md`.
3. **Check.** Confirm the branch and repo state. Note pre-existing
   changes. Follow
   [tests-pass](.agents/references/orchestration.md#tests-pass).
4. **Implement.** Dispatch `_my-implementer` for each task whose
   dependencies are `completed`. It writes one task and reports changed
   paths. It writes a failing test first when the task has testable
   behavior. Docs, config, and scaffolding are implemented directly. It
   does not commit. See `.agents/agents/_my-implementer.md`.
5. **Freeze.** When a task's writer stops, freeze its diff to a diff
   file and run its `targeted tests`.
6. **Review.** As soon as a task is frozen, dispatch a fresh
   `_my-reviewer` once on its diff. Then follow
   [review-pass](.agents/references/orchestration.md#review-pass).
7. **Commit.** As soon as the task is `completed`, follow
   `.agents/skills/my-commit/SKILL.md`. Do not wait for the other tasks,
   and do not ask again. The gate is
   [task-commit](.agents/references/orchestration.md#task-commit).
8. **Full tests.** After all tasks are `completed`, follow
   [full-suite](.agents/references/orchestration.md#full-suite).
9. **Final review.** Skip it for a one-task build. Otherwise review the
   full range (base is the commit before the first task). A fix from
   that pass is a new task. Run steps 4 to 7 for it, then follow
   [full-suite](.agents/references/orchestration.md#full-suite).
10. **Pull request.** Run `my-pr`. It pushes the branch and opens or
   updates the pull request. Do not ask.

`my-build` requires `_my-explorer`, `_my-implementer`, and
`_my-reviewer`. Stop when one is missing. Do not replace that review
with your own.

`my-security` audits with `_my-security-reviewer`. It sits outside the
`my-build` required set. `my-tidy` may clean a diff inline when
`_my-reviewer` is missing. `my-build` stops instead.

Status tokens and verdict tokens are in
`.agents/references/terms.md`. Scheduling, fan-out, recovery, and the
review brief are in `.agents/references/orchestration.md`.

`my-write` is the document loop. Agree a brief first. When no sources were
supplied, the loop also requires `_my-explorer`. One drafter writes the
outline, then the piece, after you approve the outline. A short piece skips
the outline. Reference sections that do not refer to each other use one
drafter each, all at once. Each drafted chunk runs one editor pass (structure,
then wording) and one claim-check pass, as soon as its drafter stops. One
checker runs per cited source. A chunk with no factual claim skips the check.
The drafter applies each pass's findings once. No pass runs twice. A
whole-document editor runs only for a long piece with more than one chunk.
Terms and thresholds are in `.agents/references/terms.md`. Outline approval
is not commit approval. The loop does not commit. The steps are in
`.agents/skills/my-write/SKILL.md`.

## Checkout constraints

- Ask before you install into `$HOME` or delete files.
- Keep tests and checks as strong as you found them.
- Match the surrounding style. Make the smallest change that solves the
  task.
- Personal defaults in `.agents/AGENTS.md` still apply with this file.
