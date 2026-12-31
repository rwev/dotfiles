# Terms

Use these exact tokens in agents, skills, and references. Do not paraphrase
them. Add a token here before you use it.

## Roles

| Token                   | Meaning                                                    |
| ----------------------- | ---------------------------------------------------------- |
| `coordinator`           | The main agent, or a `ticket worker` for its issue. It spawns lanes, merges reports, commits. |
| `lane`                  | One subagent with one narrow scope in a fan-out.           |
| `ticket worker`         | A `my-sweep` subagent that takes one issue. See [ticket worker](~/.agents/references/orchestration.md#ticket-worker). |
| `chunk`                 | One drafted span of a document: the whole piece, or one section. |
| `_my-explorer`          | Read-only research for one scoped question.                |
| `_my-drafter`           | Writes one document from a brief, sources, and an outline. |
| `_my-editor`            | Read-only review of one draft: structure, then wording.    |
| `_my-checker`           | Judges claims against the passages that they cite.         |
| `_my-implementer`       | Writes one task, test first.                               |
| `_my-reviewer`          | Read-only review of correctness, coverage, and clean code. |
| `_my-security-reviewer` | Read-only security audit.                                  |

## Statuses

`_my-explorer`, `_my-drafter`, and `_my-implementer` end with `Status:` and
one of `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED`, or `NEEDS_CONTEXT`. The
explorer uses only `DONE` and `NEEDS_CONTEXT`.

## Verdicts

Read-only roles end with `Verdict:`. The checker gives one per claim. Each scale goes from least to most
strict. `Needs context` is off the scale: missing input blocks the work.

| Role                    | Scale                                          |
| ----------------------- | ---------------------------------------------- |
| `_my-reviewer`          | `Approved`, `Needs fixes`                      |
| `_my-editor`            | `Approved`, `Needs edits`                      |
| `_my-checker`           | `Grounded`, `Ungrounded`                       |
| `_my-security-reviewer` | `Ship as-is`, `Ship with fixes`, `Do not ship` |
| every verdict role      | `Needs context`                                |

## Severities

`Critical`, `Important`, `Minor`, most severe first. Each role file defines
them for its job. A finding starts with `file:line`.

## Labels

| Token              | Meaning                                                                                                                                |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------- |
| `correctness`      | A `_my-reviewer` finding about logic, coverage, or secrets.                                                                            |
| `clean code`       | A `_my-reviewer` finding that shrinks the diff.                                                                                        |
| `filed`            | A `my-sweep` finding that is in an issue.                                                                                              |
| `listed`           | A `my-sweep` finding that is reported with a reason and not filed.                                                                     |
| `rejected`         | A `my-sweep` finding that is not a real problem.                                                                                       |

## Checks

| Token             | Meaning                                                              |
| ----------------- | -------------------------------------------------------------------- |
| `targeted tests`  | Tests at the plan's test seams plus tests covering the task's owned paths. |
| `check mode`      | Who runs the `targeted tests` in a build: `per-task` or `batch`. See [check mode](~/.agents/references/orchestration.md#check-mode). |
| `per-task`        | The `check mode` where each implementer runs its own `targeted tests`. |
| `batch`           | The `check mode` where only the `coordinator` runs them, in a `batch check`. |
| `batch check`     | One run of the `targeted tests` of every task that changed since the last one. See [batch check](~/.agents/references/orchestration.md#batch-check). |
| `small change`    | A task that `my-build` does without subagents. See [small change](~/.agents/references/orchestration.md#small-change). |
| `completed`       | A task whose review pass and fix pass are done and whose `targeted tests` pass. See [completed](~/.agents/references/orchestration.md#completed). |

## Document terms

| Token           | Meaning                                                                 |
| --------------- | ----------------------------------------------------------------------- |
| `short piece`   | A piece whose brief sets a length of 1,000 words or less. It skips the outline. |
| `long piece`    | A piece whose assembled draft is over 3,000 words. Only it gets a whole-document edit. |
| `factual claim` | A sentence that states a number, date, name, quote, or event, or how an outside system behaves. Definitions, steps, and opinions in the brief are not claims. |
| <a id="checker-batch"></a>`checker batch` | The most claims one `_my-checker` lane gets: 10. A `chunk` gets at most 12 lanes. Above 120 claims, make its lanes larger, all by the same amount. |

## Schemas

| Files            | Frontmatter                             | `##` headings, in order                          |
| ---------------- | --------------------------------------- | ------------------------------------------------ |
| `_my-*.md`       | `name`, `description`                   | `Process`, `Rules?`, `Report back`               |
| `my-*/SKILL.md`  | `name`, `description`, `compatibility?` | `Process`, `Dispatch?`, `Rules?`, `Report back?` |

`?` marks an optional item. Use no other `##` heading. Put the scope and
guards before the first heading.

## Anchors

- A heading is an anchor. Link to it as `path#github-slug`.
- To link to one rule, start it with `<a id="kebab-id"></a>`. Give an ID only
  to a rule that another file links to. Do not renumber or reuse an ID.
