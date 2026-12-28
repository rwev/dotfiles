---
name: my-plan
description: >-
  Scope a task before any code is written: explore how it currently
  works, surface every open decision — including ones never raised — ask
  them, and flag consequential risks. TRIGGER — invoke whenever the user
  wants a task explored, scoped, or planned before code is written (e.g.
  "how would we approach X", "plan this out", "what do we need to decide
  before starting X"). SKIP when they want it built — use my-build
  instead.
compatibility: Requires native subagents and the _my-explorer role.
---

Task: the thing the user just asked about.

Before scoping, check native subagent support and `_my-explorer`. If either
is missing, report
`Unsupported: my-plan requires native subagents and its explorer role` and
stop. Do not substitute inline exploration.

Do not edit repo files or write code. Write only the
[plan file](~/.agents/references/orchestration.md#plan-file). Follow
[orchestration](~/.agents/references/orchestration.md).

## Process

1. When a `## Answer` block for this task is in the conversation, reuse its
   findings. List what it leaves uncovered, and dispatch `_my-explorer` lanes
   for that list only. Dispatch no lane when the list is empty. Settle a gap
   yourself when one search or one file read closes it. Do not re-read what the
   block cites, unless it changed. Without such a block, first map how the
   task's area works today with `_my-explorer` lanes (for example: target code
   and patterns, callers and integration boundaries, external facts). Run lanes
   in parallel per
   [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out)
   with full task context and non-overlapping scopes. Leave tests for step 7.
   Keep raw search noise out of your context. Merge findings before deciding.
2. Enumerate every open decision, including ones never raised, across:
   - **Technical** — approach, libraries, patterns, data model/API shape.
   - **Behavioral** — edge cases, defaults, error handling, invalid input.
   - **Scope** — in vs. out; adjacent work that must not be touched.
   - **Consequence** — hard-to-reverse or high blast-radius choices.
3. Triage each decision by importance and rework cost:
   - **High importance + high rework cost** → must ask.
   - **Low on either axis** → decide yourself with a one-line reason. Do
     not ask just to be thorough.
4. For each question to ask, prepare a recommended answer with a one-line
   reason, plus realistic alternatives and trade-offs.
5. Batch questions in the native question tool (recommendation first), else
   in conversation, and wait for answers. Ask any follow-on high-bar
   decisions revealed by an answer. When no user can answer (an unattended
   run), do not wait. Print each blocking question with its recommendation and
   alternatives, then the risks and findings so far. End without a `## Plan`
   block.
6. Call out consequential risks that need no decision (perf, migration,
   security).
7. Once every decision is resolved, get the tests, seams, and their commands
   for the chosen approach only, with what they compile or share. Dispatch
   `_my-explorer` lanes for them only when the findings do not already give
   them. Search for the callers and docs of each signature, name, or token that
   changes. Give each hit to a task, or say in Findings why it needs no change.
   Then cut the tasks per
   [Task shape](~/.agents/references/orchestration.md#task-shape) and pick the
   [check mode](~/.agents/references/orchestration.md#check-mode). Then write
   the `## Plan` block and save it as the
   [plan file](~/.agents/references/orchestration.md#plan-file).

## Rules

For a trivial task, keep one row and the same fields.

## Report back

Write this block in the conversation:

```
## Plan
Task: <goal, with the ticket link>

## Decisions
| Decision | Choice | Why |
| -------- | ------ | --- |
| <decision> | <asked or autonomous choice> | <one-line reason> |

## Risks
- <consequential risk, or "none">

## Findings
- <claim — file:line, or "none">

## Tasks
| ID | Goal | Depends | Owned paths | Test seams |
| -- | ---- | ------- | ----------- | ---------- |
| T1 | <goal> | <IDs or "none"> | <paths> | <seams> |

Order: <for example "T1, T2, T3 together; then T4">

## Checks
- Mode: <per-task or batch> — <one-line reason>
- Targeted: <command that takes test paths or names>
- Full: <command>
```

Stop after the plan; start `my-build` only if asked.
