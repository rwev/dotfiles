LOG_INDENT=""
CHANGES=0
UNCHANGED=0
MODULE_CHANGES=0
MODULE_UNCHANGED=0
WARNINGS=()
BACKUPS=()
CURRENT_MODULE=""
COMPLETED_MODULES=""
PREVIEW_MIGRATIONS=()

use_color() { [[ -t "$1" && -z "${NO_COLOR:-}" && "${TERM:-}" != dumb ]]; }

info() { printf '%s%s\n' "$LOG_INDENT" "$*"; }

print_warning() {
  local tag='[warn]'
  ! use_color 1 || tag=$'\e[1;33m[warn]\e[0m'
  printf '%s%s  %s\n' "$LOG_INDENT" "$tag" "$*"
}

warn() {
  print_warning "$*"
  WARNINGS+=("$*")
}

error() {
  local tag='[error]'
  ! use_color 2 || tag=$'\e[1;31m[error]\e[0m'
  printf '%s%s %s\n' "$LOG_INDENT" "$tag" "$*" >&2
}

run() {
  ! $VERBOSE || printf '  $ %s\n' "$*"
  $DRY_RUN || "$@"
}

display_path() {
  if [[ "$1" == "$HOME"/* ]]; then
    printf '~/%s\n' "${1#"$HOME"/}"
  else
    printf '%s\n' "$1"
  fi
}

# VERB is link, create, update, remove, or add.
changed() {
  local verb="$1" path="$2" detail="${3:-}"
  if $DRY_RUN; then
    verb="would $verb"
  else
    case "$verb" in
      *e) verb="${verb}d" ;;
      *) verb="${verb}ed" ;;
    esac
  fi
  CHANGES=$((CHANGES + 1))
  MODULE_CHANGES=$((MODULE_CHANGES + 1))
  printf '  %-13s %s\n' "$verb" "$(display_path "$path")${detail:+ ($detail)}"
}

unchanged() {
  UNCHANGED=$((UNCHANGED + 1))
  MODULE_UNCHANGED=$((MODULE_UNCHANGED + 1))
  ! $VERBOSE || printf '  %-13s %s\n' unchanged "$(display_path "$1")"
}

counted() {
  if [[ "$1" == 1 ]]; then
    printf '1 %s\n' "$2"
  else
    printf '%s %ss\n' "$1" "$2"
  fi
}

begin_module() {
  CURRENT_MODULE="$1"
  LOG_INDENT="  "
  MODULE_CHANGES=0
  MODULE_UNCHANGED=0
  printf '\n%s\n' "$1"
}

end_module() {
  [[ "$MODULE_UNCHANGED" -eq 0 ]] || printf '  %s unchanged\n' "$MODULE_UNCHANGED"
  COMPLETED_MODULES+="$CURRENT_MODULE "
  LOG_INDENT=""
}

# File and directory operations
# Keep backups collision-safe, including dangling links.
backup_file() {
  local dest="$1" backup="${1}.bak" backup_base index=1 verb="backed up" line
  if [[ "$(basename "$(dirname "$dest")")" == skills ]]; then
    # A backup inside skills is still discoverable. Keep it outside that tree.
    backup="$HOME/.agents/backups/skills/$(basename "$dest").bak"
    ensure_directory "$(dirname "$backup")" || return
  fi
  backup_base="$backup"
  while [[ -e "$backup" || -L "$backup" ]]; do
    backup="${backup_base}.$index"
    index=$((index + 1))
  done
  # Callers test this status, which turns set -e off here, before they overwrite the file.
  run mv "$dest" "$backup" || return
  ! $DRY_RUN || verb="would back up"
  printf -v line '  %-13s %s' "$verb" "$(display_path "$dest") → $(display_path "$backup")"
  printf '%s\n' "$line"
  BACKUPS+=("$line")
  MODULE_CHANGES=$((MODULE_CHANGES + 1))
}

is_preview_migration() {
  local migration
  for migration in ${PREVIEW_MIGRATIONS[@]+"${PREVIEW_MIGRATIONS[@]}"}; do
    [[ "$migration" != "$1" ]] || return 0
  done
  return 1
}

# Links above HOME or a configured harness directory belong to the user, such as /tmp on macOS.
below_install_root() {
  local root
  [[ "$1" != "${HOME%/}"/* ]] || return 0
  for root in "$CLAUDE_DIR" "$COPILOT_DIR" "$OPENCODE_DIR" "$GROK_DIR"; do
    [[ "$1" != "$root" && "$1" != "$root"/* ]] || return 0
  done
  return 1
}

refuse_directory_link() {
  error "Refusing to write through directory symlink: $(display_path "$1")"
}

check_directory_path() {
  local dir="$1"
  while [[ "$dir" != / && "$dir" != . ]] && below_install_root "$dir"; do
    if [[ -L "$dir" ]]; then
      ! is_preview_migration "$dir" || return 0
      refuse_directory_link "$dir"
      return 1
    fi
    [[ ! -e "$dir" || -d "$dir" ]] || { error "Not a directory: $(display_path "$dir")"; return 1; }
    dir="$(dirname "$dir")"
  done
}

# Only migrate directory links created by this installer. Never write through
# an unknown directory link, including links in parent directories.
ensure_directory() {
  local dest="$1" legacy="${2:-}" entry name
  if [[ -L "$dest" && "$dest" != "$HOME" ]]; then
    ! is_preview_migration "$dest" || return 0
    if [[ -z "$legacy" || "$(readlink "$dest")" != "$legacy" ]]; then
      refuse_directory_link "$dest"
      return 1
    fi
    backup_file "$dest" || return
    if $DRY_RUN; then
      PREVIEW_MIGRATIONS+=("$dest")
    else
      mkdir "$dest" || return
      for entry in "$legacy"/* "$legacy"/.[!.]* "$legacy"/..?*; do
        [[ -e "$entry" || -L "$entry" ]] || continue
        name="$(basename "$entry")"
        case "$legacy" in
          "$DOTFILES_DIR/.claude/skills")
            [[ -d "$DOTFILES_DIR/.agents/skills/$name" ]] && continue ;;
          "$DOTFILES_DIR/.claude/agents"|"$DOTFILES_DIR/.opencode/agents")
            [[ -f "$DOTFILES_DIR/.agents/agents/$name" ]] && continue ;;
          "$DOTFILES_DIR/.claude/output-styles")
            [[ "$name" == my-humble-servant.md ]] && continue ;;
        esac
        ln -s "$entry" "$dest/$name" || return
      done
    fi
    changed update "$dest" "migrated from a directory link"
    return
  fi
  check_directory_path "$dest" || return
  [[ -d "$dest" ]] || run mkdir -p "$dest"
}

link_file() {
  local src="$1" dest="$2"
  if [[ -L "$dest" && "$(readlink "$dest")" == "$src" ]]; then
    unchanged "$dest"
    return
  fi
  ensure_directory "$(dirname "$dest")" || return
  [[ ! -e "$dest" && ! -L "$dest" ]] || backup_file "$dest" || return
  run ln -s "$src" "$dest" || return
  changed link "$dest"
}
