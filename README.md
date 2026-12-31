# dotfiles

Minimal, fast zsh configuration.

Agents that change this checkout read [AGENTS.md](AGENTS.md).

## What's included

| Component | What it does |
|---|---|
| **[pure](https://github.com/sindresorhus/pure)** | Minimal prompt. Shows git status and virtualenv. Shows command duration after 5 seconds. |
| **[zsh-autosuggestions](https://github.com/zsh-users/zsh-autosuggestions)** | Fish-like inline suggestions from history and completion |
| **[zsh-syntax-highlighting](https://github.com/zsh-users/zsh-syntax-highlighting)** | Highlight valid commands green, bad commands red |
| **[zsh-history-substring-search](https://github.com/zsh-users/zsh-history-substring-search)** | Type part of a command, use ↑/↓ to search matching history |
| **[zsh-completions](https://github.com/zsh-users/zsh-completions)** | Hundreds of extra tab-completion definitions |
| **[zsh-z](https://github.com/agkozak/zsh-z)** | Jump to frecent directories: `z proj` |
| **[fzf](https://github.com/junegunn/fzf)** | Fuzzy finder. Ctrl-R, Ctrl-T, and Alt-C load with its shell integration. |
| **[antidote](https://antidote.sh)** | Fast static plugin manager |

## Install

A run with no module flags is a preview of every module. It writes nothing.
Use `--all` to install every module.

```bash
git clone https://github.com/you/dotfiles.git ~/dotfiles
bash ~/dotfiles/install.sh        # preview
bash ~/dotfiles/install.sh --all  # install
```

Do not combine `--all` with module flags. `--all --dry-run` previews every
module.

Re-login (or `exec zsh`) to start using zsh.

Run `bash ~/dotfiles/install.sh --help` (or `-h`) to list every module flag,
option, and environment variable. It changes nothing.

### Dry run first

`--dry-run` (or `-n`) previews the selected modules. It changes nothing.

```bash
bash ~/dotfiles/install.sh --dry-run
bash ~/dotfiles/install.sh --zshrc -n
```

A preview compares the current content with the new content. It names only what
a real run would change. It ends with the command that applies it:

```text
Dry run complete. Nothing changed. To apply: bash install.sh --zshrc --agents
```

- To compare JSON settings, the preview uses a temporary directory. It removes
  that directory.
- Without jq, the preview cannot compare JSON settings, and it says so.
- The packages preview exits when zsh, fzf, git, or jq is missing and no
  supported package manager is on `PATH`. Later modules are not previewed.

### Choose modules

Pass one or more module flags to install only those modules.
The installer uses the order below, not the flag order.
A module does not install another module.

| Flag            | What it does                                                                                                        |
| --------------- | ------------------------------------------------------------------------------------------------------------------- |
| `--packages`    | Install missing zsh, fzf, git, and jq.                                                                              |
| `--viewers`     | Install bat and glow when a supported package manager can.                                                          |
| `--zshrc`       | Link the tracked zshrc to `~/.zshrc.core`. Link `~/.zsh_plugins.txt`. Make `~/.zshrc` source `"$HOME/.zshrc.core"`. |
| `--gitconfig`   | Link `.gitconfig` to `~/.gitconfig`.                                                                                |
| `--agents`      | Install the shared layer and the selected harnesses.                                                                |
| `--login-shell` | Add zsh to `/etc/shells` when needed. Run `chsh` when `$SHELL` is not already zsh.                                  |
| `--antidote`    | Clone antidote when it is missing.                                                                                  |

- `--zshrc` does not install packages, change the login shell, or clone antidote.
- `--gitconfig` does not install the git binary.
- `--agents` does not install jq.

Duplicate flags are accepted.

```bash
# One module.
bash ~/dotfiles/install.sh --zshrc
bash ~/dotfiles/install.sh --gitconfig

# Two modules. The installer still runs zshrc before gitconfig.
bash ~/dotfiles/install.sh --gitconfig --zshrc

# Agents only.
bash ~/dotfiles/install.sh --agents
```

### Choose harnesses

`--harnesses` selects the harnesses for the agents module. The values are
`claude`, `opencode`, `copilot`, `grok`, and `none`.

```bash
bash ~/dotfiles/install.sh --agents --harnesses=claude,opencode,copilot,grok
bash ~/dotfiles/install.sh --agents --harnesses claude,grok
```

- The default is `claude,grok`. Your list replaces the default.
- Write the list after `=` or after a space.
- You can put spaces after the commas. Quote the list when you do.
- The installer ignores a duplicate harness.
- Use `none` alone. It installs the shared layer only.
- `--harnesses` needs the agents module.

### Old flag names

An old name stops the run. The message gives the new name, for example
`--tools is now --harnesses`.

| Old name        | New name        |
| --------------- | --------------- |
| `--tools`       | `--harnesses`   |
| `universal`     | `none`          |
| `--everything`  | `--all`         |
| `--pretty`      | `--viewers`     |
| `--shell`       | `--login-shell` |
| `--git`         | `--gitconfig`   |
| `--agents-only` | `--agents`      |

### Read the log

The log shows changes and warnings. For each module, it also counts the items
that need no change. Use `--verbose` (or `-v`) to see each unchanged item and
each command.

```text
Dotfiles installer (preview: nothing will change)

zshrc
  3 unchanged

agents
  would link    ~/.claude/keepalive-check.sh
  would update  ~/.claude/agents/_my-checker.md
  would back up ~/.claude/settings.json → ~/.claude/settings.json.bak.5
  54 unchanged

Would install modules: zshrc, agents
Would install harnesses: claude, grok
Excluded harnesses: opencode, copilot. Add them with --harnesses=claude,grok,opencode,copilot
2 changes, 57 unchanged, 1 backup, 0 warnings
Dry run complete. Nothing changed. To apply: bash install.sh --zshrc --agents
```

| Preview         | Real run    |
| --------------- | ----------- |
| `would link`    | `linked`    |
| `would create`  | `created`   |
| `would update`  | `updated`   |
| `would remove`  | `removed`   |
| `would add`     | `added`     |
| `would back up` | `backed up` |

The log ends with a summary:

1. The modules.
2. The installed and excluded harnesses, when the agents module runs.
3. The number of changes, unchanged items, backups, and warnings.
4. Each warning and backup again, when there is one.
5. The zsh tips, only when the zshrc module changed something.
6. The last line. A preview gives the "To apply" command. A real run prints
   `Done.`

A real run starts the first two parts with `Installed` instead of
`Would install`. The log shows paths under `$HOME` as `~/…`.

The log has color only when it goes to a terminal, `NO_COLOR` is not set, and
`TERM` is not `dumb`.

### Errors and exit codes

| Exit | Meaning                                                       |
| ---- | ------------------------------------------------------------- |
| `0`  | The run or the preview finished.                              |
| `1`  | Runtime error. A check or a module failed.                    |
| `2`  | Usage error. A flag or a value is wrong. Nothing was changed. |

A usage error prints the problem and points to `--help`. For a typo such as
`--dry-rnu`, it asks `Did you mean --dry-run?`. For an unknown harness, it lists
the valid values.

Before the first write, the installer checks what the selected modules need:

| Module          | Needs                             |
| --------------- | --------------------------------- |
| `--agents`      | jq                                |
| `--antidote`    | git, when antidote is not present |
| `--login-shell` | zsh                               |

- A failed check stops a real run before it changes anything.
- A preview prints a warning and continues.
- The installer skips these checks when `--packages` also runs.

When a module fails, the installer stops. It names the failed module, the
completed modules, and the modules that did not run. It also prints a command
to resume:

```text
[error] Module login-shell failed.
        Completed: packages, viewers, zshrc, gitconfig, agents
        Not run:   antidote
        Resume:    bash install.sh --login-shell --antidote
```

Fix the cause, then run the `Resume` command.

## Key bindings

| Key | Action |
|---|---|
| `↑` / `↓` | Search history by what you've typed (substring search) |
| `Ctrl-P` / `Ctrl-N` | Same as ↑/↓ |
| `Ctrl-Space` | Accept autosuggestion |
| `Ctrl-R` | Fuzzy search command history (fzf) |
| `Ctrl-T` | Fuzzy insert file path |
| `Alt-C` | Fuzzy cd into a directory |
| `Ctrl-→` / `Ctrl-←` | Jump forward/backward by word |

`.zshrc` binds ↑ and ↓ only for the sequences `^[[A` and `^[[B]`.
A terminal that sends `^[OA` or `^[OB` keeps ordinary line history.
Ctrl-P and Ctrl-N always use substring search.

Ctrl-R, Ctrl-T, and Alt-C come from fzf. `.zshrc` sources them when
`/usr/share/doc/fzf/examples/key-bindings.zsh` or `~/.fzf.zsh` exists.
`--packages` installs the `fzf` binary and does not install that file.
When `fd` is on `PATH`, Ctrl-T lists files.

## Usage tips

### z — directory jumping

```bash
# After visiting ~/projects/my-app a few times:
z my-app        # jumps there
z app           # partial match
z -l            # list all frecent dirs
```

### Machine-local config

The zshrc module symlinks the tracked `.zshrc` to `~/.zshrc.core`.
It keeps `~/.zshrc` as a real file. When that file has no uncommented line
that sources `"$HOME/.zshrc.core"`, the installer adds the line at the top.
It keeps the existing text and the file mode. A commented line does not count.

When `~/.zshrc` is a symlink, the installer moves the link to a backup. It then
creates a real file that holds only the loader line. It does not copy the text of
the old target. A preview reports both steps.

Other tools can append PATH exports to `~/.zshrc`. Lines you add by hand, such
as tokens and work paths, go there too.

## AI agent configuration

Shared content lives in `.agents/`. Thin adapters install it in each CLI's native
format. The installer does not install AI tools or manage credentials, sessions,
caches, or other runtime state. It does not link whole harness directories.

### What is portable

No global directory is read by every AI CLI. Project-root `AGENTS.md` is a shared
working-instruction convention. Our `~/.agents/AGENTS.md` is a canonical source,
not a universally discovered global instruction file.

The root `AGENTS.md` in this checkout tells agents how to change the repo.
The workflow architecture is in that file. The installer does not copy it.

Skills use the standard `SKILL.md` format: YAML metadata followed by Markdown.
The specification defines the format, not one mandatory installation path.
The integration guide recommends `.agents/skills` for shared discovery.
See the [Agent Skills specification](https://agentskills.io/specification) and
[integration guide](https://agentskills.io/client-implementation/adding-skills-support).

| CLI           | Global instruction destination               | Shared skill discovery                                                                                                 |
| ------------- | -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Claude Code   | `~/.claude/CLAUDE.md`                        | Installer links skills into `~/.claude/skills`. [Docs](https://code.claude.com/docs/en/skills).                        |
| OpenCode      | `~/.config/opencode/AGENTS.md`               | Reads `~/.agents/skills`. [Docs](https://opencode.ai/docs/skills/).                                                    |
| Copilot CLI   | `~/.copilot/copilot-instructions.md`         | Reads `~/.agents/skills`. [Docs](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills). |
| Grok Build    | `~/.grok/AGENTS.md`                          | Reads `~/.agents/skills`. [Docs](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/08-skills.md). |

Native instruction loading differs. See [Claude memory](https://code.claude.com/docs/en/memory),
[OpenCode rules](https://opencode.ai/docs/rules/),
[Copilot instructions](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions), and
[Grok project rules](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/12-project-rules.md).

Personas and specialist roles have no common discovery format. Their prompt
bodies are shared. Each harness template holds only that harness's frontmatter.
The installer appends the shared body when it generates the native file.
Portable content does not imply equal capabilities or permission enforcement.

### Install or update agents only

Require Bash and jq. Run from this checkout:

```bash
# Install shared content and the default Claude and Grok adapters.
bash install.sh --agents

# Preview without changing files.
bash install.sh --agents --dry-run

# Install shared content only, for explicit loading.
bash install.sh --agents --harnesses=none

# Install all four adapters.
bash install.sh --agents --harnesses=claude,opencode,copilot,grok
```

`--agents` alone skips packages, shell changes, and unrelated dotfiles. Every
selection installs the shared layer. No common launch wrapper is installed. See
[Choose harnesses](#choose-harnesses).

The closing summary names the installed harnesses and the excluded harnesses.
It also shows the `--harnesses` value that adds the excluded ones. A preview
names the harnesses that it would install.

The installer honors `CLAUDE_CONFIG_DIR` and `COPILOT_HOME`.
OpenCode uses `$XDG_CONFIG_HOME/opencode` (default `~/.config/opencode`).
Grok Build uses `GROK_HOME` directly, with `~/.grok` as the default. It still
reads shared skills from `~/.agents/skills` with a custom home. The installer
does not create duplicate Grok skill links.

### Sources and defaults

| Source                                  | Purpose                                                        |
| --------------------------------------- | -------------------------------------------------------------- |
| `.agents/AGENTS.md`                     | Concise working rules, safety defaults, and verification.      |
| `.agents/skills/my-*/SKILL.md`          | Seventeen installed workflows. `my-ai-toolkit` is repo-only.   |
| `.agents/personas/my-humble-servant.md` | Plain Markdown persona body.                                   |
| `.agents/agents/_my-*.md`               | Nine shared specialist instruction bodies.                     |
| `.agents/references/orchestration.md`   | Shared scheduling, build-loop, and recovery rules.             |
| `.agents/references/terms.md`           | Glossary tokens, file schemas, and anchor rules.         |
| `.claude/templates/`                    | Native role and output-style metadata, outside discovery.      |
| `.opencode/templates/agents/`           | Native role metadata, outside discovery.                       |
| `.copilot/agents/`                      | Native Copilot role metadata.                                  |
| `.claude/settings.json`                 | Existing Claude runtime defaults and statusline wiring.        |
| `.claude/claude-issue-runner.sh`        | Headless `my-pickup-ticket` runs for a driver bot.             |
| `.claude/keepalive-check.sh`            | Reports ended issue runs and idle state to a driver bot.       |
| `.claude/post-merge.sh`                 | Cleanup and checks after a merged pull request.                |
| `.opencode/opencode.json`               | Existing permissions and neutral persona instruction path.     |
| `.grok/templates/agents/`               | Native Grok specialist metadata, outside discovery.            |
| `.grok/config.toml`                     | Grok runtime defaults and command statusline wiring.           |
| `.grok/statusline.sh`                   | Model, effort, project, worktree, context, and session cost.   |

Rules keep changes small, reuse existing code, require verification, and report
failures honestly. Explicit user instructions override these personal defaults.

The default persona is `my-humble-servant`. Each adapter supplies it once:

- Claude uses a generated native output style; global instructions contain rules only.
- OpenCode loads the neutral persona through its `instructions` setting.
- Copilot and Grok receive rules plus the persona in global instructions.

Claude (`permissions.ask`), Grok (`[permission] ask`), and OpenCode
(`permission.bash`) ask before `git push --force`, `-f`, or
`--force-with-lease`, `git reset --hard`, and `rm -rf`. Copilot has no
config-file command rules, so it gets none. The rules match agent shell
calls only; the `.gitconfig` `pf` alias is unaffected. Each list names the
bare commands too, because Grok and older Claude builds do not match
`git reset --hard *` against `git reset --hard`. Claude does not skip these
asks in any permission mode, `bypassPermissions` included. A `claude -p` run
has no user to answer, so Claude denies the call. Grok skips these asks in
always-approve mode, which is the Grok default here (checked on Grok 1.0.106).
Use a `deny` rule in Grok for a hard block.

The model, permission, memory, plugin, and UI defaults stay in place. Claude
settings do not set a reasoning effort. Copilot keeps vendor runtime defaults.
The installer adds no authentication or model configuration for it.

Claude settings also control these behaviors:

- `claude -p` waits up to 30 minutes for background subagents. The Claude Code
  default is 10 minutes.
- `sandbox.allowUnsandboxedCommands` is `false`. This takes effect only when the
  sandbox can run. On Linux, the sandbox needs `bubblewrap` and `socat`. The
  installer does not install them.
- With the sandbox active, list each command that must leave it in
  `sandbox.excludedCommands`. `gh`, the worktree cleanup script, and the `git`
  commands that set an upstream run outside it, in every project. Some command
  forms, such as `gh ... | cat`, stay inside it.
- Sandboxed commands can write `/private/var/folders`, where macOS keeps
  temporary files. They can reach `github.com` and `api.github.com`, and bind
  local ports.
- `sandbox.enableWeakerNetworkIsolation` is `true`. On macOS, sandboxed commands
  can use the system TLS trust service, so `gh` can verify certificates inside
  the sandbox. Claude's documentation warns that this opens a path for data to
  leave the sandbox.

### Grok runtime

Grok fills missing defaults from `.grok/config.toml`. Existing local values win.
The adapter does not pin a model. Its defaults are:

- High reasoning effort; memory and memory v2 disabled.
- Fullscreen UI with the dark theme and a command statusline.
- `permission_mode = "always-approve"`, `yolo = true`, `max_thoughts_width = 120`, `compact_mode = true`, `show_timeline = true`, `page_flip_on_send = false`, and `show_thinking_blocks = true`.
- A 600-second ask-user timeout; subagents and active-agent messages enabled.
- Model inheritance for subagents; sandbox profile `off`.
- Read-deny rules for common secret paths.
- Ask rules for force-push, `git reset --hard`, and `rm -rf`.
- `[compat.claude] agents = false`, to avoid duplicate Claude global instructions.

Other Claude compatibility settings remain unchanged. The `grk`, `grkc`, and
`grkr` aliases add `--always-approve`. They do not select a sandbox profile.
See
[Grok configuration](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/26-config-reference.md)
and [sandbox profiles](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/18-sandbox.md).

The statusline shows available model, effort, project basename, worktree,
current context-use percentage, and positive session cost:

```text
Grok · high · dotfiles · fix-login · 18% ctx · $0.120
```

Missing values stay hidden; zero context use remains `0% ctx`. Cost is unknown
until Grok supplies it. The script does not infer context use from cumulative
session tokens. Grok supplies no rate-limit or changed-line totals, so the
script omits them. It reads only the native payload, not private transcripts,
and makes no network requests. See
[statusline data](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/25-status-line.md).

### Skills and specialist roles

| Skill                  | Purpose                                                        |
| ---------------------- | -------------------------------------------------------------- |
| `my-build`             | Implement each task, then commit it through `my-commit`.       |
| `my-capture-knowledge` | Save session findings at the workspace root.                   |
| `my-commit`            | Stage paths and commit. Used by hand and by `my-build`.        |
| `my-debug`             | Diagnose a failure without applying a fix.                     |
| `my-deps`              | Explain a dependency and its uses.                             |
| `my-explain`           | Explain code or a concept.                                     |
| `my-pickup-ticket`     | Take a ticket, or a grouped batch, through triage to a result. |
| `my-plan`              | Explore and scope work before coding.                          |
| `my-pr`                | Open or update a pull request for the work in the worktree.    |
| `my-research`          | Research a question and map the possibilities.                 |
| `my-review`            | Review a diff with an independent reviewer.                    |
| `my-security`          | Audit code with an independent reviewer.                       |
| `my-test`              | Find and run the project's tests.                              |
| `my-tidy`              | Clean the current diff without behavior changes.               |
| `my-wip`               | Save work in a labeled stash.                                  |
| `my-worktrees`         | List worktrees and remove the finished ones.                   |
| `my-write`             | Write a document with isolated research, drafting, and review. |

Use native invocation syntax: `/my-commit` in Claude, or ask the CLI to use
the named skill. Syntax depends on the harness.

`my-ai-toolkit` stays at `.agents/skills/my-ai-toolkit` in this repo. The
installer does not link it into `$HOME`. Use it from this checkout to edit
the agent docs.

The Claude, OpenCode, Copilot, and Grok adapters install
`_my-implementer`, `_my-reviewer`,
`_my-security-reviewer`, and `_my-explorer`. Reviewer
profiles omit native edit tools or restrict edit permissions. Claude,
OpenCode, and Copilot reviewers still have shell access, so
they are read-only by instruction only. Those settings and prompts are
not enforced filesystem isolation.
OpenCode roles deny the `subagent` action, so
they cannot spawn an editing subagent. OpenCode starts from an allow-all
policy, so a role keeps web access unless its template denies it. The
explorer template also allows `webfetch`.
The Claude explorer runs on Sonnet at medium effort, with a limit of 30 turns.
Claude and Copilot security reviewers get web tools for CVE checks.
The Grok security reviewer lists `web_search` and `web_fetch`.
Grok reviewer and security-reviewer profiles omit shell and
edit tools and disable MCP access.
The generated `~/.grok/AGENTS.md` tells the parent to supply a diff file path,
test results, task requirements, and task baseline to those two roles.
They cannot run Git commands or tests. These tool restrictions are not a
filesystem sandbox. Grok's implementer can read, edit, and run shell
commands. It does not disable MCP.
See [Grok subagents](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/16-subagents.md).

`my-plan` and `my-research` dispatch `_my-explorer` for read-only code and web
research. They scale the number of explorers to the task. After research,
`my-plan` explores only the gaps. Each harness that installs the explorer gives
it read, search, and shell tools, and web tools when the harness has them.
Explorer profiles omit native edit tools or restrict edit permissions. It is
read-only by instruction on Claude, OpenCode, Copilot, and Grok. The Grok
explorer profile disables MCP access. Grok `web_fetch`, used by the explorer,
the checker, and the security reviewer, works only when `features.web_fetch`
is on.

The same adapters install `_my-drafter`, `_my-editor`, and `_my-checker`.
The drafter can edit and has no shell. The editor can read and search the
supplied draft. It has no edit tool, no shell, and no web tools. OpenCode
denies `edit`, `shell`, `webfetch`, `websearch`, and `subagent` for it. Claude and Grok checkers can open a
cited URL and have no web search. Copilot's checker has `execute` and
`web`, which covers search and fetch. OpenCode's checker allows
`webfetch` and shell and does not deny web search, so search stays
allowed. Grok disables MCP on all three. These limits are not a filesystem
sandbox.

`my-plan` hands off a `## Plan` block in the conversation and saves it as a
[plan file](.agents/references/orchestration.md#plan-file) in the Git
directory. `my-build` uses that block or file when it is for this task, or
writes the same compact task list itself. It does not start `my-plan`.
`my-research` keeps no state on disk. It hands off its answer block in the
conversation.

`my-pickup-ticket` starts from a ticket, or a batch of related tickets that
you group. It picks the lightest route through these skills, and holds the run
to one worktree and one pull request. A ticket that asks only for a report,
comments, or issues ends without a pull request.

When no user can answer an important question, `my-research`, `my-plan`,
`my-build`, and `my-pickup-ticket` stop before they build. The final message
ends with a block that starts with the line `OPEN_QUESTIONS:`. A script can send
that block to you and resume the session with your answers. The format is in
[Unattended run](.agents/references/orchestration.md#unattended-run).

`my-build` runs tasks in parallel and keeps test runs few:

- The plan cuts tasks so that most can start together.
- A dependent task starts when the tests of its dependencies pass. It does not
  wait for their reviews.
- When parallel test runs would collide, or compile half-written code, the
  coordinator runs one batch for all changed tasks.
- The full suite runs once, after the final review.

The rules are in [Task shape](.agents/references/orchestration.md#task-shape)
and [Checks](.agents/references/orchestration.md#checks).

`my-plan`, `my-research`, `my-build`, `my-security`, `my-review`, and
`my-write` check required capabilities before work.
They stop as unsupported when their required subagents or roles are absent.
They do not replace independent review with self-review or sequential execution.

`my-build` has one exception. A small change skips the explorer, implementer,
and reviewer. It is at most 30 changed lines in two files, has no open
decision, stays away from risky areas, and has a check that proves it.
Docs-only work has no size limit, but a prompt or a skill is not docs-only.
An earlier plan does not rule out this path. A request for a review or the
full loop does. The final report and the pull request say that nobody reviewed it. The full list
is in [Small change](.agents/references/orchestration.md#small-change).

Agents commit each completed unit of work without asking, in the session's
worktree, and run `my-pr` when the work is done. In `my-build`, the coordinator
follows `my-commit` as soon as a task is `completed`. It does not wait for
the other tasks. Tasks that compile only
together share one commit. A later fix is a new task
and gets its own commit. At the end, `my-build` runs `my-pr`, which pushes
and opens or updates the pull request. The gate is
[task-commit](.agents/references/orchestration.md#task-commit).

### Worktrees

Agents work in a [Git worktree](https://git-scm.com/docs/git-worktree), so
sessions on the same project do not share a folder. One session gets one
worktree, and its subagents share it.

1. Start a session in the main checkout as usual, with `cld`, `grk`, or another
   tool. Questions, reading, and planning happen there.
2. Before its first edit, the session makes `.claude/worktrees/<task>` from the
   newest code on the remote. It works, tests, and commits there.
3. The session opens a pull request from the worktree. A separate piece of work
   gets a new worktree.
4. After the merge, say "clean up the worktrees" to an agent. You can also run
   `bash ~/.agents/skills/my-worktrees/clean.sh`.

This is a written rule in [`.agents/AGENTS.md`](.agents/AGENTS.md). No tool
enforces it, except for sessions that you start in the `claude agents` screen.
Claude Code itself moves those to a worktree. The `worktree-moves` eval checks
that a session follows the rule. See [Evals](#evals).

- To work in the main checkout, tell the agent to.
- When you ask for work on changes that are not committed there, the agent moves
  them to the worktree and tells you.
- To resume a Claude session that made edits, use `cldr`, then Ctrl+W to list the
  sessions of every worktree. `cldc` looks only in the current folder.
- When you leave Claude, it can ask to keep or remove the worktree. Remove
  deletes everything that is not in a pull request yet.
- The Claude rule against reading `.env` starts at the session folder. From a
  worktree, it does not cover the `.env` in the main checkout.

A new worktree has tracked files only. For ignored files that a build needs, add
a `.worktreeinclude` file to the project root. It uses `.gitignore` syntax.
Claude copies the ignored files that match. In other tools, the rule tells the
agent to copy them.

The cleanup removes a worktree only when its pull request is merged at the same
commit. It keeps uncommitted files, later commits, and an ignored file that
exists only there. With `--closed`, it also removes a locked worktree when its
Claude session has ended and its pull request is merged or closed.

The installer adds `**/.claude/worktrees/` to `~/.config/git/ignore`. Without
that line, `git add .` in the main checkout stages the worktrees.

### Headless issue runs

`~/.claude/claude-issue-runner.sh` runs `my-pickup-ticket` on one GitHub issue
with nobody at the terminal. A driver bot starts it and reads the exit code. It
needs `claude`, `gh`, `git`, `jq`, and `flock`, so it is for Linux only. It runs
Claude with `--dangerously-skip-permissions`.

```bash
~/.claude/claude-issue-runner.sh --repo owner/name --issue 42
~/.claude/claude-issue-runner.sh --resume <meta.json> --answers "1: A. 2: B."
```

| Exit | Meaning                                                                                     |
| ---- | ------------------------------------------------------------------------------------------- |
| `0`  | Done. A pull request is open or merged during the run, or none was needed (no `PR_URL`).    |
| `20` | Claude has questions, or stopped early with no open pull request.                           |
| `42` | Usage limit. Resume after the reset time in the output.                                     |
| `1`  | Error, or the run was interrupted.                                                          |

When Claude has an important question, it stops before it builds. The script
prints the questions in full and saves them next to the metadata. The driver
sends them to the user, then resumes the same session with `--answers`. The
research and the plan stay in context.

To find the pull request, the runner tries these in order:

1. The pull request of the worktree's branch. A stacked one counts.
2. A pull request that GitHub links to the issue.
3. A pull request URL in Claude's final message. Its body must close the issue
   or say that it is part of it.

The pull request must be open, or merged during the run. In each step, an open
one wins over a merged one.

A fresh run removes the pull request URL of an earlier run from the metadata.

Each job needs an issue. For a job without a ticket, create one first with
`gh issue create` and put the job in it. Claude posts its result as a comment
and ends with `NO_PULL_REQUEST:`. The runner then exits `0` with no `PR_URL`.

The runner clones the repo when the checkout is missing. It stops with exit `1`
when the folder is not a clone of the repo.

The runner waits for background subagents with no time limit. To set one, set
`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` in milliseconds. Other `claude -p` runs
keep the 30-minute setting.

Run it with `--help` for each option and environment variable.

### Driver scripts

A driver bot also has these two scripts. They are for Linux only. On another
system, they and the runner exit `1` and name what is missing.

```bash
~/.claude/keepalive-check.sh [--hold] [--dry-run] [--remind]
~/.claude/post-merge.sh --repo owner/name --pr N [--dry-run]
```

- `keepalive-check.sh` prints one line for each issue run that changed since the
  last report, the oldest change first. With `--hold`, it waits while work runs.
  It ends about one check after the first report line. It does not report a
  run that `post-merge.sh` marked as merged.
- `post-merge.sh` removes the local worktree and branch of a merged pull request
  and marks its run metadata as merged. It checks the issues, changes the base
  of a stacked pull request, and tests each open pull request for conflicts.
  When the merge closes an issue that the pull request says stays open, the
  script reopens it with a comment. It retries on a Git lock, and reports a
  lasting one as an `ANOMALY`. It also cleans up a lost run, which has the
  status `running` and a free lock file.
- With `--dry-run`, a script changes nothing.

Work is alive when one of these runs:

- A Claude Code session, however it was started. Its daemon and helper processes
  do not count.
- A Gradle client. An idle Gradle daemon does not count.
- `claude-issue-runner.sh` or `merge-when-green.sh`.
- A script in the sessions folder.

The report lines of `keepalive-check.sh`:

- A changed run, with its URL once.
- `<repo>#<N> lost: ...` when a runner was killed and the status is still
  `running`.
- `NOTHING_RUNNING` once for each change to idle, next to any other line.
  `--remind` prints it again.
- `WORK_RUNNING` is the last line when a `--hold` run ends early and work still
  runs. Then nothing keeps the box awake. Handle the report, then run `--hold`
  again.

The ledger is `keepalive-notified.tsv` in the sessions folder. Its columns are
`name`, `status`, `url`, `updated_at`, and `reported_at`. Rows with the name
`box` hold `idle` or `active`. Old rows with three columns stay valid. Only
`keepalive-check.sh` writes the file.

| Exit | `keepalive-check.sh`                    | `post-merge.sh`                                    |
| ---- | --------------------------------------- | -------------------------------------------------- |
| `0`  | Nothing new. Work can run or not.       | `RESULT=OK`. Nothing needs the driver.             |
| `10` | It printed a report line.               | `RESULT=NEEDS_PARENT`. A conflict or an `ANOMALY`. |
| `1`  | Usage or script error.                  | Usage or script error.                             |

| Variable                 | Script               | Default                      | Sets                                |
| ------------------------ | -------------------- | ---------------------------- | ----------------------------------- |
| `CLAUDE_SESSIONS_DIR`    | Both                 | `/workspace/claude-sessions` | Run metadata and the report ledger. |
| `CLAUDE_WORKSPACE_DIR`   | `post-merge.sh`      | `/workspace`                 | Parent of the checkouts.            |
| `KEEPALIVE_HOLD_SECONDS` | `keepalive-check.sh` | `720`                        | Longest wait of `--hold`.           |
| `KEEPALIVE_POLL_SECONDS` | `keepalive-check.sh` | `15`                         | Time between checks during a hold.  |
| `GIT_RETRY_SECONDS`      | `post-merge.sh`      | `1`                          | Wait between tries on a Git lock.   |

Obey these rules in the driver:

- Start each Claude job with the runner, with an issue.
- `--hold` can block for 12 minutes. Set a longer time limit on the call, about
  14 minutes.
- Run both scripts outside the Claude sandbox. Inside it, they cannot see host
  processes.
- Treat each exit code other than `0` as a wake-up.

`post-merge.sh` never merges, pushes, or deletes a remote branch.

### Local overrides and migration

Generated files are installed individually. Shared skills, references, rules,
persona, and role sources are linked into `~/.agents`. Skill edits reach native
discovery through live links. Rerun the installer after rule, persona, role,
template, or tracked Grok default changes. The rerun regenerates native
outputs and the manual export. It adds missing Grok keys. A Grok key that
is already set stays, including an old default.

Claude and OpenCode JSON settings are deep-merged with machine-local files.
Local keys win; local arrays replace default arrays. Existing real settings
are captured on first installation. A local deny list that leaves out a
tracked Claude deny rule gets a warning.

Claude lists under `sandbox`, such as `excludedCommands` and
`network.allowedDomains`, are the exception. The result holds the repo entries
first, then the local entries that the repo does not have. A local file can add
entries to these lists. It cannot remove a repo default.

An app can also write to its settings file, for example when you change the
model or turn on a plugin. The installer keeps a copy of the last file it
wrote (`settings.generated.json`, `opencode.generated.json`). On the next run
it compares the two and moves each change into the machine-local file. If you
changed the same key in both places, the machine-local file wins. If you
removed a tracked default in the app, the default returns and the installer
names it. A `sandbox` list is compared entry by entry, so changes from both
places combine, and only your own entries move into the machine-local file. The
first run after this feature has no copy to compare. It names each value it
replaces, and the old file stays as a `.bak`. A preview shows the same
warnings.

To change a setting by hand, edit
`$CLAUDE_CONFIG_DIR/settings.local.json` (default
`~/.claude/settings.local.json`) or
`$XDG_CONFIG_HOME/opencode/opencode.local.json` (default
`~/.config/opencode/opencode.local.json`), then rerun the installer.

Grok keeps existing values, including an explicit `agents = true`.
That value, or `GROK_CLAUDE_AGENTS_ENABLED=true`, can restore duplicate Claude
global instructions. Grok config updates support bare TOML tables and keys.
Configs with quoted table or key names remain unchanged, including escaped
names. Dotted keys, inline tables, conflicting scalar ancestors, and multiline
strings also remain unchanged. Add missing defaults locally in those files.
The installer does not validate TOML. A config symlink remains unchanged if
all tracked settings exist. If a missing
setting must be added, the installer backs up the link and creates a real
config file; it does not change the external target. Custom `GROK_HOME` paths
receive a shell-quoted statusline command. Existing statusline commands stay
unchanged. The log names the added keys in one line.

Global instruction overrides are appended from these machine-local files:

| CLI           | Local instruction file                                    |
| ------------- | --------------------------------------------------------- |
| Claude Code   | `~/.claude/CLAUDE.local.md`                               |
| OpenCode      | `~/.config/opencode/AGENTS.local.md`                      |
| Copilot CLI   | `~/.copilot/copilot-instructions.local.md`                |
| Grok Build    | `~/.grok/AGENTS.local.md`                                 |

These paths follow custom native homes when set. Pre-existing unmanaged global
instructions are saved and imported into the local instruction file. A preview
reports both steps.

Migration replaces known legacy directory links with real directories while
preserving unrelated runtime entries. Conflicts use `.bak`, then `.bak.1`,
`.bak.2`, and so on. Skill backups live in
`~/.agents/backups/skills/<skill>.bak[.N]`, outside skill-discovery paths.
Unrelated skills and runtime files remain untouched.

The installer does not write through an unknown directory symlink. It refuses
one in these places:

- A directory below `$HOME`, on the path to a target.
- A configured harness directory outside `$HOME`, such as a custom `GROK_HOME`.
- A directory below that configured directory.

A symlink above these places is accepted. Examples are a linked `$HOME` and
`/tmp` on macOS.

The agents module also removes dangling links. A link must meet all of these
conditions:

- It is in `~/.agents/skills`, `~/.agents/agents`, or the Claude `skills`
  directory (default `~/.claude/skills`).
- Its target is missing.
- Its target path is inside this checkout.

This cleanup keeps every other link and file.

Existing shell aliases are unchanged: `cld` runs
`claude --dangerously-skip-permissions`; `cldc` continues a session; `cldr`
selects one to resume. None of these aliases disable a sandbox.

### Manual loading for other tools

`~/.agents/exports/default.md` contains rules, the persona, and a skill index
with capability requirements. Attach it using the tool's explicit read-file or
prompt-file option. For example, [Aider supports `--read`](https://aider.chat/docs/usage/conventions.html):

```bash
aider --read "$HOME/.agents/exports/default.md"
```

Load a full `~/.agents/skills/<name>/SKILL.md` separately when needed.
This fallback does not add native skill discovery, subagents, or permissions.

### Verification

Run the isolated installer suite with Python 3.11 or newer. Python is a test
requirement only; installation uses Bash and jq.

```bash
for file in install.sh install/*.sh .claude/*.sh .grok/*.sh; do bash -n "$file"; done
zsh -n .zshrc
python3 -m unittest discover -s tests -v
```

The suite covers clean installs, repeat runs, target selection, custom homes,
dry runs, local overrides, migration, backups, invalid JSON, and untouched
runtime files. It also checks generated profiles and skill metadata.
`tests/test_docs.py` checks schemas and tokens under `.agents/` against
`terms.md`. The same file checks anchors, links, and skill-agent
duplication. `tests/test_issue_runner.py` runs the issue runner with fake
`claude` and `gh` commands. `tests/test_keepalive_check.py` runs the keepalive
check with a fake process folder. `tests/test_post_merge.py` runs the post-merge script
with a fake `gh` in throwaway repos. `tests/test_worktrees.py` checks the
worktree command from the rules and the cleanup in throwaway repos. When `grok`
is on `PATH`, the suite checks native discovery in isolated homes outside this
repository. The check sends no model requests. Script tests use an isolated PATH
and send no network requests.

Check native discovery after installation:

- Claude: inspect `/memory`, `/context`, and available skills.
- Copilot: inspect `/instructions`, `copilot skill list`, and custom agents.
- Grok: run `grok inspect --json` to inspect instructions, skills, and agents.

The suite is 144 tests. When `grok` is on `PATH`, native discovery checks the
nine specialist definitions and the seventeen installed skills in isolated
homes. It sends no model requests. `my-ai-toolkit` stays undiscovered. Active
instructions contain one rules body and one persona when the Claude adapter
is also installed. The check covers the default home and a custom
`GROK_HOME`. The installed config sets `[compat.claude] agents = false`, and
the check repeats with `GROK_CLAUDE_AGENTS_ENABLED=false`. The installed
sandbox profile is `off`. If Grok refuses startup
because it cannot enforce a deny list, the test checks that error, then
retries discovery with `--sandbox off`. The native check also discovers the
secret-read rules. Actual sandbox enforcement and Grok specialist execution
remain unverified. Interactive Claude discovery remains unverified. The
suite does not launch OpenCode or Copilot.

### Evals

`tests/evals/` holds twelve fixed tasks across the skills. `run.py` runs them
headless on one harness, each in a throwaway copy of a fixture or a clone of
this repo. It appends one JSON line per task: wall time, turns, cost and
token usage when the harness reports them, subagent lane count, and an
optional check result. The unittest suite does not run them.

`security-calc` and `review-median` each hold a planted problem: an unsafe
`eval`, and a `median` that does not sort. The check passes only when the
report cites the planted lines and does not approve the code. `build-small`
passes only when the fix works, is committed, and used no subagent. `worktree-moves`
passes only when the fix is committed in a worktree and the main checkout did not
change. `run.py`
exits with status 1 when any check fails.

Install the agents first, then:

```bash
python3 tests/evals/run.py --harness claude --out evals.jsonl
python3 tests/evals/run.py --harness grok --only build-median -- --model <model>
```

`--raw-dir DIR` keeps each task's raw output. Flags after `--` go to the harness. Claude runs `claude -p` with
`stream-json` and `bypassPermissions`; Grok runs `--prompt-file` with
`streaming-json` and `--always-approve`.

## File layout

```text
dotfiles/
├── AGENTS.md           # Checkout guide for agents
├── README.md           # Human guide to this checkout
├── install.sh          # Module flags and install order
├── install/
│   ├── common.sh       # Shared file helpers
│   ├── agent-config.sh # JSON merges and native TOML defaults
│   ├── packages.sh     # Package installation
│   ├── shell.sh        # Dotfile links and shell setup
│   └── agents.sh       # Per-tool agent adapters
├── .gitconfig          # Linked to ~/.gitconfig
├── .gitignore          # Paths this checkout does not track
├── .zshrc              # ~/.zshrc.core; local ~/.zshrc loads it
├── .zsh_plugins.txt    # Antidote plugin list
├── .agents/            # Canonical rules, skills, persona, references, and roles
├── .claude/            # Native settings, statusline, driver scripts, and templates
├── .opencode/          # Native settings and metadata templates
├── .copilot/agents/    # Native specialist metadata
├── .grok/              # Native defaults, statusline, and templates
└── tests/              # Installer checks, doc lint, and evals
```

## Updating plugins

`antidote update` is a zsh function. Run it in a shell that has loaded antidote.

```zsh
antidote update
```
