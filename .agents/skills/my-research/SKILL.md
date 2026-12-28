---
name: my-research
description: >-
  Answer a research question and brainstorm the possibilities around it.
  TRIGGER — invoke whenever the user wants a question researched,
  options explored, or approaches compared (e.g. "research X", "what are
  the options for X", "compare approaches to X"). SKIP for one file,
  symbol, or concept (my-explain), one dependency (my-deps), a bug or
  test failure (my-debug), scoping before code (my-plan), or building
  (my-build).
compatibility: Requires native subagents and the _my-explorer role.
---

Question: the thing the user just asked about.

Before research, check native subagent support and `_my-explorer`. If
either is missing, report
`Unsupported: my-research requires native subagents and its explorer role`
and stop. Do not substitute inline research.

Do not edit files or write code. Follow
[orchestration](~/.agents/references/orchestration.md).

## Process

1. Restate the question in one sentence. Ask once if two readings diverge.
2. Brainstorm distinct sub-questions and competing possibilities. Group
   sub-questions that read the same sources into one lane. Then dispatch
   `_my-explorer` lanes per
   [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out).
   Give each lane the full question, its single scope, and where to look
   (codebase, web, or both). You brainstorm; the explorer only checks its
   scope.
3. On `NEEDS_CONTEXT`, answer what you can. Ask the user only when you
   cannot answer. When no user can answer, here or in step 1, follow
   [Unattended run](~/.agents/references/orchestration.md#unattended-run).
4. Judge each possibility from merged evidence: `supported` (evidence
   agrees), `ruled out` (evidence contradicts), or `open` (undecided or
   unchecked).

## Report back

Write this block in the conversation:

```
## Answer
<direct answer to the question>

## Possibilities
| Possibility | Result                        | Why        |
| ----------- | ----------------------------- | ---------- |
| <name>      | supported, open, or ruled out | <evidence> |

## Evidence
- <confirmed finding — file:line or URL>

## Open
<unresolved questions, or "none">
```

Omit the Possibilities table when there are no real alternatives. Stop
after the answer; start `my-plan` only if asked.
