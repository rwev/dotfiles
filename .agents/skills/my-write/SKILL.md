---
name: my-write
description: >-
  Write a document with isolated research, drafting, editing, and tightening.
  TRIGGER — invoke whenever the user wants a document written (e.g. "write
  the guide", "draft a briefing", "produce a research report", "write this
  up for readers"). SKIP for a session note — use my-capture-knowledge.
  SKIP for a code change — use my-build.
compatibility: Requires native subagents and the _my-drafter, _my-editor, _my-checker, and _my-tightener roles.
---

Document: the piece the user just asked for.

Before any lane, check native subagents and `_my-drafter`, `_my-editor`,
`_my-checker`, and `_my-tightener`. If any are missing, report
`Unsupported: my-write requires native subagents and its drafter, editor,
checker, and tightener roles` and stop. Do not draft, edit, or tighten
in this chat.

When no sources were supplied, also require `_my-explorer`. If it is
missing, stop as unsupported and name that role. Do not research in this
chat.

Follow [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out)
and [edit-pass](~/.agents/references/orchestration.md#edit-pass).

## Process

1. Agree the brief before a lane starts. It records audience and what that
   audience already knows, purpose, genre (procedure, reference, report, or
   briefing), length, terms with definitions and acronym expansions, the
   questions to answer, a path outside `.agents`, and a style sheet. Length
   is a guide. Context the audience needs overrides it. A
   procedure points at the global
   [Writing prose](~/.agents/AGENTS.md#writing-prose) rules. Any other
   genre says to lead with the point and use one wording for one meaning.
2. If the user already supplied sources, skip the lanes and pass that
   set. Otherwise ask each `_my-explorer` a question whose answer holds
   one claim, one locator, and one quote, and read those from its normal
   report. Do not invent a merge.
3. Ask a fresh `_my-drafter` for the outline alone. Show it and wait.
   Outline approval is not commit approval.
4. Ask a fresh `_my-drafter` to compose at the brief's path. Use one
   drafter for the whole piece, except when the genre is reference and
   the approved outline says sections do not refer to each other. Then
   start one drafter per section together, under
   [shared-resources](~/.agents/references/orchestration.md#shared-resources).
   Each drafted span is a `chunk`. Start steps 5 to 7 for a chunk when its
   drafter stops. Do not wait for other chunks.
5. Edit: ask a fresh `_my-editor` to read the chunk. Resume that chunk's
   `_my-drafter` once for Critical and Important findings.
6. Check: break the chunk's text into one-sentence claims with pronouns
   filled in. Dispatch one `_my-checker` lane per claim, all together.
   Resume `_my-drafter` once for the `Ungrounded` claims, limited to
   evidence already returned.
7. Tighten: ask a fresh `_my-tightener` after step 6. Resume
   `_my-drafter` once to apply the shorter replacements.
8. Whole-document edit: skip this step when the piece is one chunk.
   Otherwise ask a fresh `_my-editor` to read the assembled text. A fix
   from this pass is a new chunk. Run steps 5 to 7 for it.

## Dispatch

- `_my-explorer`: the question, and where to look. Omit the piece and
  the other lanes.
- Outline writer: the brief, the style sheet, and the source list.
  Pass: outline. See
  [`_my-drafter`](~/.agents/agents/_my-drafter.md).
- Composition writer: the accepted brief, the style sheet, the approved
  outline, and the source list. Pass: draft.
  Each section brief includes the line `Independent reference sections`.
- `_my-editor`: the brief, the outline, the path to the draft, and the
  source list. For a section chunk, name the section. See
  [`_my-editor`](~/.agents/agents/_my-editor.md).
- `_my-checker`: one sentence and the passage it cites. Omit the piece.
  See [`_my-checker`](~/.agents/agents/_my-checker.md).
- `_my-tightener`: the path to the draft, the style sheet, the terms,
  the genre, and the editor verdict. See
  [`_my-tightener`](~/.agents/agents/_my-tightener.md).

## Rules

- Keep `_my-reviewer` and `_my-implementer` off this loop.
- Resume `_my-drafter` for each fix pass.
- Leave the pull request unopened. Do not commit.
- Omit this chat, search logs, a writer diary, the writer's reasoning,
  a preferred ending, and a hoped-for verdict from every lane.
- Do not send the draft back to its writer for a verdict. Do not
  convene writers until they agree.
- Do not attach the article to a checker lane, even though fan-out
  gives other lanes a target list.
- Checkers do not extract those sentences.

## Report back

Give the path, each editor verdict, each claim that was `Ungrounded` and
how the fix pass changed it, the tightener verdict, and any drafter
`Concerns:`.
