---
name: my-write
description: >-
  Write a document with isolated research, drafting, and editing.
  TRIGGER — invoke whenever the user wants a document written (e.g. "write
  the guide", "draft a briefing", "produce a research report", "write this
  up for readers"). SKIP for a session note — use my-capture-knowledge.
  SKIP for a code change — use my-build.
compatibility: Requires native subagents and the _my-drafter, _my-editor, and _my-checker roles.
---

Document: the piece the user just asked for.

Before any lane, check native subagents and `_my-drafter`, `_my-editor`,
and `_my-checker`. If any are missing, report
`Unsupported: my-write requires native subagents and its drafter, editor,
and checker roles` and stop. Do not draft or edit in this chat.

When no sources were supplied, also require `_my-explorer`. If it is
missing, stop as unsupported and name that role. Do not research in this
chat.

Follow [Parallel fan-out](~/.agents/references/orchestration.md#parallel-fan-out)
and [edit-pass](~/.agents/references/orchestration.md#edit-pass).

## Process

1. Agree the brief before a lane starts. It records audience and what that
   audience already knows, purpose, genre (procedure, reference, report, or
   briefing), length, terms with definitions and acronym expansions, the
   questions to answer, a path outside `.agents`, and a style sheet. In a repo,
   the path is in the session's [worktree](~/.agents/AGENTS.md#worktree). Length
   is a guide that sets whether the piece is a
   [short piece](~/.agents/references/terms.md#document-terms). Context the
   audience needs overrides it. A procedure points at the global
   [Writing prose](~/.agents/AGENTS.md#writing-prose) rules. Any other
   genre says to lead with the point and use one wording for one meaning.
2. If the user already supplied sources, skip the lanes and pass that
   set. Otherwise start one `_my-explorer` per source, all together. A
   source is one file, one URL, or one coherent source area. Ask each for
   every fact the brief's questions need from its source, each with a
   locator and a quote. Read their normal reports. Do not invent a merge.
3. Skip this step for a `short piece`, unless the user asks for an outline.
   Otherwise ask a fresh `_my-drafter` for the outline alone. Show it and
   wait. When no user can answer, follow
   [Unattended run](~/.agents/references/orchestration.md#unattended-run) and
   continue.
4. Ask a fresh `_my-drafter` to compose at the brief's path. Say that no
   outline exists when step 3 was skipped. Use one drafter for the whole
   piece, except when the genre is reference and the approved outline says
   sections do not refer to each other. Then start one drafter per section
   together, under
   [shared-resources](~/.agents/references/orchestration.md#shared-resources).
   Each drafted span is a `chunk`. Start steps 5 and 6 for a chunk when its
   drafter stops. Do not wait for other chunks.
   When the piece needs long exact text, such as a table of line references,
   the drafter writes one marker line per block, `{{BLOCK <id>}}`. The
   `coordinator` inserts each block from its source with a script, and confirms
   that it equals the source. This is not drafting. Do it before step 5.
5. Edit: ask a fresh `_my-editor` to read the chunk, structure first, then
   wording. Resume that chunk's `_my-drafter` once for Critical and
   Important findings.
6. Check: skip this step when the chunk has no `factual claim`. Otherwise
   break its text into one-sentence claims with pronouns filled in. Give each
   claim every passage it cites. Keep a claim that cites two sources whole. For
   a claim about a search, such as that nothing else calls a function, the
   passage is the command and its output. For a claim that a source lacks
   something, the passage is the whole source. Fill each `_my-checker` lane
   up to a [checker batch](~/.agents/references/terms.md#checker-batch), with
   claims that share a source together, and start all lanes together.
   Resume `_my-drafter` once for the `Ungrounded` claims, limited to evidence
   already returned. For a claim in an inserted block, the `coordinator`
   corrects the data that the script inserts, never a cited file, and runs the
   script again.
7. Whole-document edit: run this step only for a `long piece` with more than
   one chunk. Ask a fresh `_my-editor` to read the assembled text. A fix from
   this pass is a new chunk. Run steps 5 and 6 for it.

## Dispatch

- `_my-explorer`: its source, the brief's questions, and where to look.
  Omit the piece and the other lanes.
- Outline writer: the brief, the style sheet, and the source list.
  Pass: outline. See
  [`_my-drafter`](~/.agents/agents/_my-drafter.md).
- Composition writer: the accepted brief, the style sheet, the approved
  outline when one exists, the source list, and the marker line of each
  inserted block. Pass: draft.
  Each section brief includes the line `Independent reference sections`.
- `_my-editor`: the brief with its genre, terms, and style sheet, the
  outline when one exists, the path to the draft, and the source list. For a
  section chunk, name the section. See
  [`_my-editor`](~/.agents/agents/_my-editor.md).
- `_my-checker`: one
  [checker batch](~/.agents/references/terms.md#checker-batch) of claims, each
  a sentence with every passage it cites. Omit the piece. See
  [`_my-checker`](~/.agents/agents/_my-checker.md).

## Rules

- Keep `_my-reviewer` and `_my-implementer` off this loop.
- Resume `_my-drafter` for each fix pass. Without resume, follow
  [no-resume](~/.agents/references/orchestration.md#no-resume).
- Omit this chat, search logs, a writer diary, the writer's reasoning,
  a preferred ending, and a hoped-for verdict from every lane.
- Do not send the draft back to its writer for a verdict. Do not
  convene writers until they agree.
- Do not attach the article to a checker lane, even though fan-out
  gives other lanes their scope. A checker sees only its claims and
  their passages.
- Checkers do not extract those sentences.

## Report back

Give the path, each editor verdict, each claim that was `Ungrounded` and
how the fix pass changed it, any drafter `Concerns:`, and each skipped step
(outline, claim check, whole-document edit).
