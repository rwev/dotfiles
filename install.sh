#!/usr/bin/env bash
# Dotfiles installer
# Usage: bash install.sh --help
set -euo pipefail

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRY_RUN=false
VERBOSE=false
ALL=false
HARNESSES=claude,grok
HARNESSES_GIVEN=false
SELECTED_HARNESSES=()
SELECTED_MODULES=" "
PACKAGE_MANAGER=""
ZSHRC_CHANGED=false
FINISHED=false

# Module flags, in run order: name:function:help.
MODULES=(
  "packages:install_packages:Install zsh, fzf, git, jq, and other missing packages"
  "viewers:install_pretty_print_tools:Install bat and glow to view files and markdown"
  "zshrc:install_zshrc:Link zsh config files and add the ~/.zshrc loader"
  "gitconfig:link_gitconfig:Link the git config"
  "agents:install_agents:Install agent rules, skills, and roles for --harnesses"
  "login-shell:set_default_shell:Set zsh as the default login shell"
  "antidote:install_antidote:Clone the antidote zsh plugin manager"
)

source "$DOTFILES_DIR/install/common.sh"

usage() {
  local entry name
  cat <<'USAGE'
Usage: bash install.sh [options] [--all | module flags]

With no module flags, the installer previews all modules and changes
nothing. Use --all to install all modules. With module flags, only those
run. Modules always run in the order below.

Module flags:
USAGE
  for entry in "${MODULES[@]}"; do
    name="${entry%%:*}"
    entry="${entry#*:}"
    printf '  --%-16s %s\n' "$name" "${entry#*:}"
  done
  cat <<'USAGE'

Options:
  --all              Install all modules. Do not combine with module flags.
  --harnesses=LIST   Agent harnesses, comma-separated: claude, opencode,
                     copilot, grok. Default: claude,grok. Use "none" alone
                     for the shared ~/.agents layer only. Needs the agents
                     module. "--harnesses LIST" also works.
  -n, --dry-run      Show what would change. Change nothing.
  -v, --verbose      Also show unchanged items and commands.
  -h, --help         Show this help and exit.

Exit status: 0 on success, 1 on a runtime error, 2 on a usage error.

Environment:
  HOME               Install target for links and config.
  CLAUDE_CONFIG_DIR  Claude config dir (default: $HOME/.claude).
  COPILOT_HOME       Copilot config dir (default: $HOME/.copilot).
  XDG_CONFIG_HOME    OpenCode config is $XDG_CONFIG_HOME/opencode
                     (default: $HOME/.config/opencode).
  GROK_HOME          Grok config dir (default: $HOME/.grok).
  XDG_DATA_HOME      antidote dir is $XDG_DATA_HOME/antidote
                     (default: $HOME/.local/share/antidote).
  SHELL              The login-shell module skips chsh if this is already zsh.
  NO_COLOR           Set to print without color.

Examples:
  bash install.sh                  # preview all modules; change nothing
  bash install.sh --all            # install all modules
  bash install.sh --gitconfig --zshrc
  bash install.sh --agents --dry-run
  bash install.sh --agents --harnesses=claude,opencode,copilot,grok
USAGE
}

usage_error() {
  error "$1"
  printf 'Run bash install.sh --help for options.\n' >&2
  exit 2
}

module_selected() {
  [[ "$SELECTED_MODULES" == *" $1 "* ]]
}

select_module() {
  local entry
  for entry in "${MODULES[@]}"; do
    [[ "$1" == "${entry%%:*}" ]] || continue
    module_selected "$1" || SELECTED_MODULES+="$1 "
    return 0
  done
  return 1
}

# Levenshtein distance. The result is in DISTANCE, so that no call needs a subshell.
edit_distance() {
  local a="$1" b="$2" i j above diagonal best row=()
  for ((j = 0; j <= ${#b}; j++)); do
    row[j]=$j
  done
  for ((i = 1; i <= ${#a}; i++)); do
    diagonal=${row[0]}
    row[0]=$i
    for ((j = 1; j <= ${#b}; j++)); do
      above=${row[j]}
      best=$diagonal
      [[ "${a:i-1:1}" == "${b:j-1:1}" ]] || best=$((diagonal + 1))
      ((best <= above + 1)) || best=$((above + 1))
      ((best <= row[j - 1] + 1)) || best=$((row[j - 1] + 1))
      row[j]=$best
      diagonal=$above
    done
  done
  DISTANCE=${row[${#b}]}
}

unknown_argument() {
  local entry flag suggestion="" closest=3
  local flags=(--all --dry-run --verbose --help --harnesses)
  for entry in "${MODULES[@]}"; do
    flags+=("--${entry%%:*}")
  done
  for flag in "${flags[@]}"; do
    edit_distance "${1%%=*}" "$flag"
    if ((DISTANCE < closest)); then
      suggestion="$flag"
      closest=$DISTANCE
    fi
  done
  usage_error "Unknown argument: $1${suggestion:+. Did you mean $suggestion?}"
}

# Validate HARNESSES, fill SELECTED_HARNESSES, and drop spaces and duplicates.
parse_harnesses() {
  local list="$HARNESSES" name names
  while [[ "$list" == *", "* ]]; do
    list="${list//, /,}"
  done
  [[ -n "${list//[[:space:]]/}" && "$list" != ,* && "$list" != *, && "$list" != *,,* ]] ||
    usage_error "Invalid harness list: $HARNESSES"
  IFS=, read -r -a names <<< "$list"
  for name in "${names[@]}"; do
    case "$name" in
      claude|opencode|copilot|grok)
        [[ " ${SELECTED_HARNESSES[*]-} " == *" $name "* ]] || SELECTED_HARNESSES+=("$name") ;;
      none) [[ ${#names[@]} -eq 1 ]] || usage_error "none must be used alone" ;;
      universal) usage_error "universal is now none" ;;
      *) usage_error "Unknown harness: $name (valid: claude, opencode, copilot, grok, none)" ;;
    esac
  done
  local IFS=,
  HARNESSES="${SELECTED_HARNESSES[*]-}"
  HARNESSES="${HARNESSES:-none}"
}

for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
  esac
done

while [[ $# -gt 0 ]]; do
  arg="$1"
  shift
  case "$arg" in
    -n|--dry-run) DRY_RUN=true ;;
    -v|--verbose) VERBOSE=true ;;
    --all) ALL=true ;;
    --harnesses=) usage_error "--harnesses requires a value" ;;
    --harnesses=*) HARNESSES="${arg#--harnesses=}"; HARNESSES_GIVEN=true ;;
    --harnesses)
      [[ -n "${1:-}" && "${1:-}" != -* ]] || usage_error "--harnesses requires a value"
      HARNESSES="$1"
      HARNESSES_GIVEN=true
      shift ;;
    --tools|--tools=*) usage_error "--tools is now --harnesses" ;;
    --everything) usage_error "--everything is now --all" ;;
    --pretty) usage_error "--pretty is now --viewers" ;;
    --shell) usage_error "--shell is now --login-shell" ;;
    --git) usage_error "--git is now --gitconfig" ;;
    --agents-only) usage_error "--agents-only is now --agents" ;;
    --?*) select_module "${arg#--}" || unknown_argument "$arg" ;;
    *) unknown_argument "$arg" ;;
  esac
done

if $ALL && [[ "$SELECTED_MODULES" != " " ]]; then
  usage_error "--all cannot be combined with module flags"
fi

if [[ "$SELECTED_MODULES" == " " ]]; then
  $ALL || DRY_RUN=true
  ALL=true
  for entry in "${MODULES[@]}"; do
    select_module "${entry%%:*}"
  done
fi

parse_harnesses
if $HARNESSES_GIVEN && ! module_selected agents; then
  usage_error "--harnesses requires the agents module"
fi

# A trailing slash hides a directory link from the symlink guard.
without_trailing_slashes() {
  local path="$1"
  while [[ "$path" == ?*/ ]]; do
    path="${path%/}"
  done
  printf '%s\n' "$path"
}

HOME="$(without_trailing_slashes "$HOME")"
[[ -z "${XDG_CONFIG_HOME:-}" ]] || XDG_CONFIG_HOME="$(without_trailing_slashes "$XDG_CONFIG_HOME")"
CLAUDE_DIR="$(without_trailing_slashes "${CLAUDE_CONFIG_DIR:-$HOME/.claude}")"
COPILOT_DIR="$(without_trailing_slashes "${COPILOT_HOME:-$HOME/.copilot}")"
OPENCODE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
GROK_DIR="$(without_trailing_slashes "${GROK_HOME:-$HOME/.grok}")"
ANTIDOTE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/antidote"

source "$DOTFILES_DIR/install/agent-config.sh"
source "$DOTFILES_DIR/install/packages.sh"
source "$DOTFILES_DIR/install/shell.sh"

source "$DOTFILES_DIR/install/agents.sh"

# A real run stops on a missing command. A preview only warns.
require_command() {
  local name="$1" failure="$2" warning="$3"
  command -v "$name" &>/dev/null && return
  if $DRY_RUN; then
    warn "$warning"
  else
    error "$failure"
    exit 1
  fi
}

check_requirements() {
  local installs_packages=false
  ! module_selected packages || installs_packages=true

  # A preview installs no package, so without jq it cannot compare JSON even with --packages.
  if module_selected agents && { $DRY_RUN || ! $installs_packages; }; then
    require_command jq "jq is required for agent installation" \
      "jq is missing. A real run needs it for the agents module; --packages installs it."
  fi
  ! $installs_packages || return 0
  if module_selected antidote && [[ ! -d "$ANTIDOTE_DIR" ]]; then
    require_command git "git is required for the antidote module" \
      "git is missing. A real run needs it for the antidote module; --packages installs it."
  fi
  if module_selected login-shell; then
    require_command zsh "zsh is required for the login-shell module" \
      "zsh is missing. A real run needs it for the login-shell module; --packages installs it."
  fi
}

# The command that runs the given flags with the same harnesses.
install_command() {
  local command="bash install.sh $*"
  if $HARNESSES_GIVEN && [[ " $* " == *" --agents "* || " $* " == *" --all "* ]]; then
    command+=" --harnesses=$HARNESSES"
  fi
  printf '%s\n' "$command"
}

report_failure() {
  ! $FINISHED || return 0
  local entry name completed="" pending="" resume=()
  for entry in "${MODULES[@]}"; do
    name="${entry%%:*}"
    module_selected "$name" || continue
    if [[ " $COMPLETED_MODULES" == *" $name "* ]]; then
      completed+="${completed:+, }$name"
      continue
    fi
    resume+=("--$name")
    [[ "$name" == "$CURRENT_MODULE" ]] || pending+="${pending:+, }$name"
  done
  ! $DRY_RUN || resume+=(--dry-run)

  LOG_INDENT=""
  error "Module $CURRENT_MODULE failed."
  printf '        Completed: %s\n        Not run:   %s\n        Resume:    %s\n' \
    "${completed:-none}" "${pending:-none}" "$(install_command "${resume[@]}")" >&2
  # Bash 3.2 can report status 0 here after an unbound variable.
  exit 1
}

print_summary() {
  local entry name line modules="" flags=() verb="Installed"
  for entry in "${MODULES[@]}"; do
    name="${entry%%:*}"
    module_selected "$name" || continue
    modules+="${modules:+, }$name"
    flags+=("--$name")
  done
  ! $ALL || flags=(--all)
  ! $DRY_RUN || verb="Would install"

  printf '\n%s modules: %s\n' "$verb" "$modules"
  if module_selected agents; then
    summarize_harnesses
  fi
  printf '%s, %s unchanged, %s, %s\n' "$(counted "$CHANGES" change)" "$UNCHANGED" \
    "$(counted "${#BACKUPS[@]}" backup)" "$(counted "${#WARNINGS[@]}" warning)"
  for line in ${WARNINGS[@]+"${WARNINGS[@]}"}; do
    print_warning "$line"
  done
  for line in ${BACKUPS[@]+"${BACKUPS[@]}"}; do
    printf '%s\n' "$line"
  done

  if $DRY_RUN; then
    printf 'Dry run complete. Nothing changed. To apply: %s\n' "$(install_command "${flags[@]}")"
    return
  fi
  if $ZSHRC_CHANGED; then
    info "Start a new zsh session to load everything."
    info "On first launch, antidote will clone all plugins (takes ~10s)."
    info "Tip: ~/.zshrc is untracked — machine-specific lines (installer PATH appends, etc.) belong there."
  fi
  printf 'Done.\n'
}

# Main
main() {
  local entry name module_function title="Dotfiles installer"
  ! $DRY_RUN || title+=" (preview: nothing will change)"
  printf '%s\n' "$title"

  check_requirements
  if module_selected packages || module_selected viewers; then
    select_package_manager
  fi

  trap report_failure EXIT
  for entry in "${MODULES[@]}"; do
    name="${entry%%:*}"
    module_selected "$name" || continue
    module_function="${entry#*:}"
    begin_module "$name"
    # A plain call keeps set -e active inside the module.
    "${module_function%%:*}"
    end_module
    [[ "$name" != zshrc || "$MODULE_CHANGES" -eq 0 ]] || ZSHRC_CHANGED=true
  done
  FINISHED=true

  print_summary
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main
fi
