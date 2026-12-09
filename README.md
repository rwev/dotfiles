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

A run with no module flags is a dry run of every module. It writes nothing.
Use `--everything` to install every module.

```bash
git clone https://github.com/you/dotfiles.git ~/dotfiles
bash ~/dotfiles/install.sh               # preview
bash ~/dotfiles/install.sh --everything  # install
```

`--everything` cannot be combined with module flags or `--agents-only`.
`--everything --dry-run` previews every module.

Re-login (or `exec zsh`) to start using zsh.

Run `bash ~/dotfiles/install.sh --help` (or `-h`) to list every module flag,
option, and environment variable. It changes nothing.

### Dry run first

`--dry-run` writes nothing. It previews only the selected modules.
The packages preview exits when zsh, fzf, git, or jq is missing and no
supported package manager is on `PATH`. Later modules are not previewed.

```bash
bash ~/dotfiles/install.sh --dry-run
```

A dry run prints `Would install modules:` and the selected names.
A real run prints `Installed modules:` and the selected names.
With no module flags or with `--everything`, those names are `packages, pretty, zshrc, git, agents, shell, antidote`.

### Choose modules

Pass one or more module flags to install only those modules.
The installer uses the order below, not the flag order.
A module does not install another module.

| Flag         | What it does                                                                                                        |
| ------------ | ------------------------------------------------------------------------------------------------------------------- |
| `--packages` | Install missing zsh, fzf, git, and jq.                                                                              |
| `--pretty`   | Install bat and glow when a supported package manager can.                                                          |
| `--zshrc`    | Link the tracked zshrc to `~/.zshrc.core`. Link `~/.zsh_plugins.txt`. Make `~/.zshrc` source `"$HOME/.zshrc.core"`. |
| `--git`      | Link `.gitconfig` to `~/.gitconfig`.                                                                                |
| `--agents`   | Install the shared layer and the selected harnesses.                                                                |
| `--shell`    | Add zsh to `/etc/shells` when needed. Run `chsh` when `$SHELL` is not already zsh.                                  |
| `--antidote` | Clone antidote when it is missing.                                                                                  |

- `--zshrc` does not install packages, change the login shell, or clone antidote.
- `--git` does not install the git binary.
- `--agents` does not install jq.
- jq must be on `PATH` for the agents module. A dry run does not install it.

Duplicate flags are accepted. An unknown argument fails.
The installer prints `Unknown argument:`.

`--agents-only` is an alias for only the agents module.
It still works with `--dry-run` and `--tools`.
Combining it with a different module flag is an error.
The installer prints `--agents-only cannot be combined with other module flags`.
`--agents` selects the same module, so `--agents-only --agents` is accepted.
Use `--agents` to combine agents with other modules.

`--tools` selects harnesses.
It defaults to `claude,grok` when the agents module runs.
`--tools` replaces that default.
An unknown tool fails. The installer prints `Unknown tool:`.
An empty list, a leading comma, a trailing comma, or `,,` fails first.
The installer prints `Invalid tool list:`.
Use `universal` alone. Otherwise the installer prints `universal must be used alone`.
Passing a valid `--tools` list when agents is not selected is an error.
The installer prints `--tools requires the agents module`.
The other harness examples in this file stay valid.

```bash
# One module.
bash ~/dotfiles/install.sh --zshrc
bash ~/dotfiles/install.sh --git

# Two modules. The installer still runs zshrc before git.
bash ~/dotfiles/install.sh --git --zshrc

# Agents only.
bash ~/dotfiles/install.sh --agents-only

# Agents with an explicit harness list.
bash ~/dotfiles/install.sh --agents --tools=claude,opencode,copilot,grok,pi
```

More `--agents-only` examples are under "Install or update agents only".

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
It leaves `~/.zshrc` as a real file. When that file does not already
source `"$HOME/.zshrc.core"`, the installer prepends the line and keeps
the existing text. Other tools can append PATH exports there. Lines you
add by hand, such as tokens and work paths, go there too.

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
| Pi            | `~/.pi/agent/AGENTS.md`                      | Reads `~/.agents/skills`. [Docs](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md). |

Native instruction loading differs. See [Claude memory](https://code.claude.com/docs/en/memory),
[OpenCode rules](https://opencode.ai/docs/rules/),
[Copilot instructions](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions), and
[Grok project rules](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/12-project-rules.md), and
[Pi configuration](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/configuration.md).

Personas and specialist roles have no common discovery format. Their prompt
bodies are shared. Each harness template holds only that harness's frontmatter.
The installer appends the shared body when it generates the native file.
Portable content does not imply equal capabilities or permission enforcement.

### Install or update agents only

Require Bash and jq. Run from this checkout:

```bash
# Install shared content and the default Claude and Grok adapters.
bash install.sh --agents-only

# Preview without changing files.
bash install.sh --agents-only --dry-run

# Install shared content only, for explicit loading.
bash install.sh --agents-only --tools=universal

# Install all five adapters.
bash install.sh --agents-only --tools=claude,opencode,copilot,grok,pi
```

`--agents-only` skips packages, shell changes, and unrelated dotfiles.
`--tools` also selects adapters during the normal full bootstrap. Omit it to
select Claude and Grok Build. OpenCode, Copilot, and Pi install only when
you list them. `--tools` replaces the default list. To keep Claude
and Grok, list them too. Every selection installs the shared layer. Use
`universal` alone. No common launch wrapper is installed.

At the end of the agent step, the installer prints the installed harnesses and
the excluded harnesses. A dry run prints the harnesses it would install.

The installer honors `CLAUDE_CONFIG_DIR` and `COPILOT_HOME`.
OpenCode uses `$XDG_CONFIG_HOME/opencode` (default `~/.config/opencode`).
Grok Build uses `GROK_HOME` directly, with `~/.grok` as the default. It still
reads shared skills from `~/.agents/skills` with a custom home. The installer
does not create duplicate Grok skill links.
Pi uses `PI_CODING_AGENT_DIR`, with `~/.pi/agent` as the default.

### Sources and defaults

| Source                                  | Purpose                                                        |
| --------------------------------------- | -------------------------------------------------------------- |
| `.agents/AGENTS.md`                     | Concise working rules, safety defaults, and verification.      |
| `.agents/skills/my-*/SKILL.md`          | Fifteen installed workflows. `my-ai-toolkit` is repo-only.     |
| `.agents/personas/my-humble-servant.md` | Plain Markdown persona body.                                   |
| `.agents/agents/_my-*.md`               | Nine shared specialist instruction bodies.                     |
| `.agents/references/orchestration.md`   | Shared scheduling, build-loop, and recovery rules.             |
| `.agents/references/terms.md`           | Glossary tokens, file schemas, and anchor rules.         |
| `.claude/templates/`                    | Native role and output-style metadata, outside discovery.      |
| `.opencode/templates/agents/`           | Native role metadata, outside discovery.                       |
| `.copilot/agents/`                      | Native Copilot role metadata.                                  |
| `.claude/settings.json`                 | Existing Claude runtime defaults and statusline wiring.        |
| `.opencode/opencode.json`               | Existing permissions and neutral persona instruction path.     |
| `.grok/templates/agents/`               | Native Grok specialist metadata, outside discovery.            |
| `.grok/config.toml`                     | Grok runtime defaults and command statusline wiring.           |
| `.grok/statusline.sh`                   | Model, effort, project, branch, context use, and session cost. |
| `.pi/templates/agents/`                 | Native Pi specialist metadata, outside discovery.              |
| `.pi/my-subagents.ts`                   | Pi `subagent` tool, outside project extension discovery.       |
| `.pi/my-footer.ts`                      | Pi one-line footer in the Claude statusline order.             |
| `.pi/my-gruvbox.json`                   | Pi Gruvbox Dark theme.                                         |
| `.pi/my-typescript-lsp.ts`              | Pi TypeScript diagnostics, hover, and definition tools.        |

Rules keep changes small, reuse existing code, require verification, and report
failures honestly. Explicit user instructions override these personal defaults.

The default persona is `my-humble-servant`. Each adapter supplies it once:

- Claude uses a generated native output style; global instructions contain rules only.
- OpenCode loads the neutral persona through its `instructions` setting.
- Copilot, Grok, and Pi receive rules plus the persona in global instructions.

Claude (`permissions.ask`), Grok (`[permission] ask`), and OpenCode
(`permission.bash`) ask before `git push --force`, `-f`, or
`--force-with-lease`, `git reset --hard`, and `rm -rf`. Copilot and Pi have no
config-file command rules, so they get none. The rules match agent shell
calls only; the `.gitconfig` `pf` alias is unaffected. Each list names the
bare commands too, because Grok and older Claude builds do not match
`git reset --hard *` against `git reset --hard`. Claude and Grok skip these
asks in `bypassPermissions` or always-approve mode, which is the Grok default
here (checked on Grok 1.0.106). Use a `deny` rule there for a hard block.

Existing model, reasoning, permission, memory, plugin, and UI defaults stay in
place. Copilot keeps vendor runtime defaults. The installer adds no
authentication or model configuration for it.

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

The statusline shows available model, effort, project basename, branch,
current context-use percentage, and positive session cost:

```text
Grok · high · dotfiles · branch · 18% ctx · $0.120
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
| `my-plan`              | Explore and scope work before coding.                          |
| `my-pr`                | Push the branch and open or update a pull request.             |
| `my-research`          | Research a question and map the possibilities.                 |
| `my-review`            | Review a diff with an independent reviewer.                    |
| `my-security`          | Audit code with an independent reviewer.                       |
| `my-test`              | Find and run the project's tests.                              |
| `my-tidy`              | Clean the current diff without behavior changes.               |
| `my-wip`               | Save work in a labeled stash.                                  |
| `my-write`             | Write a document with isolated research, drafting, and review. |

Use native invocation syntax: `/my-commit` in Claude, or ask the CLI to use
the named skill. Syntax depends on the harness.

`my-ai-toolkit` stays at `.agents/skills/my-ai-toolkit` in this repo. The
installer does not link it into `$HOME`. Use it from this checkout to edit
the agent docs.

The Claude, OpenCode, Copilot, Grok, and Pi adapters install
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

Pi has no native subagents. The Pi adapter links `.pi/my-subagents.ts`
into `~/.pi/agent/extensions` and generates the roles into
`~/.pi/agent/agents`. The extension adds a `subagent` tool. Each call
starts a fresh `pi -p` child with the role prompt, the parent's model,
and the role's `--tools` allowlist. Pi has no web tools. The reviewer,
security reviewer, and editor get `read`, `grep`,
`find`, and `ls` only. The drafter adds `edit` and `write`. The explorer
and the checker add `bash`. The implementer adds `edit`, `write`, and
`bash`. The Pi security reviewer has no web access. The explorer and the
checker reach the web through shell only. A child starts with
`--no-extensions`, `--no-skills`, `--no-prompt-templates`, and
`--no-mcp`, and with `DOTFILES_PI_SUBAGENT` set. The extension registers
no tool when that variable is set, so a child cannot start a subagent.
The generated `~/.pi/agent/AGENTS.md` has the same review context as
Grok. These limits are not a filesystem sandbox. See
[Pi extensions](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md).

The Pi adapter also links the `my-gruvbox` theme into
`~/.pi/agent/themes`. It uses the medium-contrast dark
[Gruvbox](https://github.com/morhetz/gruvbox) palette (background `#282828`),
which is MIT licensed. The installer sets `"theme": "my-gruvbox"` in
`~/.pi/agent/settings.json` only when that file has no `theme`. It keeps
every other key and saves the old file as `settings.json.bak`. A settings
file that is not a JSON object stays unchanged, and the installer warns.
The `my-footer` extension replaces Pi's two-line footer with one line in
the order of the Claude statusline: model, directory, git branch, session
cost, and context use. It adds the thinking level after the model, and
it shows the statuses that other extensions set. Context use turns
yellow above 70% and red above 90%. Pi does not report the Claude
statusline's line counts or session limit. The footer is Pi code, so it
does not run the Claude script. Subagent children start with
`--no-extensions` and print mode has no footer, so the footer does not
affect them. Select another theme with `/settings`; the installer keeps
that choice. See [Pi themes](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/themes.md).

Pi has no built-in language server support. The `my-typescript-lsp`
extension adds `ts_diagnostics`, `ts_hover`, and `ts_definition`. It runs
`tsc --lsp --stdio`, the language server inside
[TypeScript 7](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/),
one process for each project root. It starts that process on first use and
stops it when the session ends. After a `write` or `edit` of a TypeScript or
JavaScript file, the errors in that file join the tool result. The
extension prefers a project's own `node_modules/.bin/tsc`, then `tsc` on
`PATH`. It needs version 7 or newer. `typescript-language-server` does not
work with TypeScript 7. When no such `tsc` exists, the installer warns, the
extension adds no tools, and Pi shows a notice at startup. Install one with
`npm i -g typescript`. The installer never runs npm. Subagent children start
with `--no-extensions`, so they have no TypeScript tools. They can run `tsc`
through `bash` when their role allows it. Community packages such as
`pi-lsp-extension` cover more languages. The installer does not use them,
because they run unreviewed third-party code with full permissions.

`my-plan` and `my-research` dispatch `_my-explorer` for read-only code and web
research. Each harness that installs it gives it read, search, and shell
tools, and web tools when the harness has them.
Explorer profiles omit native edit tools or restrict edit permissions. It is
read-only by instruction on Claude, OpenCode, Copilot, Grok, and Pi. The Grok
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

`my-plan`, `my-research`, and `my-build` keep no state on disk. `my-plan` hands
off a `## Plan` block in the conversation. `my-build` uses that block when it
is for this task, or writes the same compact task list itself. It does not
start `my-plan`. `my-research` hands off its answer block in the conversation.

`my-plan`, `my-research`, `my-build`, `my-security`, `my-review`, and
`my-write` check required capabilities before work.
They stop as unsupported when their required subagents or roles are absent.
They do not replace independent review with self-review or sequential execution.
An approved `my-build` task list authorizes one commit per `completed` task.
The coordinator follows `my-commit` as soon as that task is `completed`.
It does not wait for
the other tasks, and it does not ask again. A later fix is a new task
and gets its own commit. At the end, `my-build` runs `my-pr`, which pushes
and opens or updates the pull request. The gate is
[task-commit](.agents/references/orchestration.md#task-commit).

### Local overrides and migration

Generated files are installed individually. Shared skills, references, rules,
persona, and role sources are linked into `~/.agents`. Skill edits reach native
discovery through live links. Rerun the installer after rule, persona, role,
template, or tracked Grok default changes. The rerun regenerates native
outputs and the manual export. It adds missing Grok keys. A Grok key that
is already set stays, including an old default.

Claude and OpenCode JSON settings are deep-merged with machine-local files.
Local keys win; local arrays replace default arrays. Existing real settings
are captured on first installation. Edit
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
unchanged.

Global instruction overrides are appended from these machine-local files:

| CLI           | Local instruction file                                    |
| ------------- | --------------------------------------------------------- |
| Claude Code   | `~/.claude/CLAUDE.local.md`                               |
| OpenCode      | `~/.config/opencode/AGENTS.local.md`                      |
| Copilot CLI   | `~/.copilot/copilot-instructions.local.md`                |
| Grok Build    | `~/.grok/AGENTS.local.md`                                 |
| Pi            | `~/.pi/agent/AGENTS.local.md`                             |

These paths follow custom native homes when set. Pre-existing unmanaged global
instructions are saved and imported into the local instruction file.

Migration replaces known legacy directory links with real directories while
preserving unrelated runtime entries. Unknown directory symlinks are rejected;
the installer does not write through them. Conflicts use `.bak`, then `.bak.1`,
`.bak.2`, and so on. Skill backups live in
`~/.agents/backups/skills/<skill>.bak[.N]`, outside skill-discovery paths.
Unrelated skills and runtime files remain untouched.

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
for file in install.sh install/*.sh .grok/*.sh; do bash -n "$file"; done
zsh -n .zshrc
python3 -m unittest discover -s tests -v
```

The suite covers clean installs, repeat runs, target selection, custom homes,
dry runs, local overrides, migration, backups, invalid JSON, and untouched
runtime files. It also checks generated profiles and skill metadata.
`tests/test_docs.py` checks schemas and tokens under `.agents/` against
`terms.md`. The same file checks anchors, links, and skill-agent
duplication. When `grok` is on `PATH`, the suite checks native
discovery in isolated homes outside this repository. The check sends no model requests. Script tests use an isolated
PATH and send no network requests.

Check native discovery after installation:

- Claude: inspect `/memory`, `/context`, and available skills.
- Copilot: inspect `/instructions`, `copilot skill list`, and custom agents.
- Grok: run `grok inspect --json` to inspect instructions, skills, and agents.
- Pi: inspect the startup diagnostics, then run `/skill:my-commit`. Ask Pi
  which agents its `subagent` tool lists.

The suite is 103 tests. When `grok` is on `PATH`, native discovery checks the
nine specialist definitions and the fifteen installed skills in isolated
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

When `pi` is on `PATH`, the suite runs Pi against a local fake model. The
parent dispatches a role, and the test checks the tools that the child
offers. It also checks that a child with `DOTFILES_PI_SUBAGENT` set, or
with `--no-extensions`, has no `subagent` tool. A second test checks that
the TypeScript tools appear only when a TypeScript 7 `tsc` exists, and that
`ts_diagnostics` reports an error. It sends no real model requests.

### Evals

`tests/evals/` holds ten fixed tasks across the skills. `run.py` runs them
headless on one harness, each in a throwaway copy of a fixture or a clone of
this repo. It appends one JSON line per task: wall time, turns, cost and
token usage when the harness reports them, subagent lane count, and an
optional check result. The unittest suite does not run them. Install the
agents first, then:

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
├── .claude/            # Native settings, statusline, and metadata templates
├── .opencode/          # Native settings and metadata templates
├── .copilot/agents/    # Native specialist metadata
├── .grok/              # Native defaults, statusline, and templates
├── .pi/                # Subagent and footer extensions, theme, and templates
└── tests/              # Installer checks, doc lint, and evals
```

## Updating plugins

`antidote update` is a zsh function. Run it in a shell that has loaded antidote.

```zsh
antidote update
```
