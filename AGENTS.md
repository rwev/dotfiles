# AGENTS.md

Instructions for agents that edit this checkout. People start at
[README.md](README.md).

This repository installs a minimal zsh setup and a shared agent layer.
Thin adapters install that layer for Claude, OpenCode, Copilot, and Grok.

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
for file in install.sh install/*.sh .claude/*.sh .grok/*.sh; do bash -n "$file"; done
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

Skills and references own the loops. Follow the linked files for the rules.

- `my-build` is the implementation loop: `.agents/skills/my-build/SKILL.md`.
- `my-write` is the document loop: `.agents/skills/my-write/SKILL.md`.
- Scheduling, fan-out, recovery, and the review brief:
  `.agents/references/orchestration.md`.
- Status, verdict, and document tokens: `.agents/references/terms.md`.

## Checkout constraints

- Ask before you install into `$HOME` or delete files.
- Keep tests and checks as strong as you found them.
- Match the surrounding style. Make the smallest change that solves the
  task.
- Personal defaults in `.agents/AGENTS.md` still apply with this file.
