#!/usr/bin/env bash
# Remove worktrees whose pull request is merged. Keep each one that holds work.
# With --closed, also take a locked one whose session ended and whose pull request
# is merged or closed.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/git-lib.sh"

dry_run=false
closed=false
only=""
save=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=true ;;
    --closed) closed=true ;;
    --branch=?*) only="${arg#--branch=}" ;;
    --save-local-properties) save=true ;;
    *) printf 'Usage: clean.sh [--dry-run] [--closed] [--branch=NAME] [--save-local-properties]\n' >&2; exit 2 ;;
  esac
done

here="$(git rev-parse --show-toplevel)"
worktrees="$(git worktree list --porcelain)"
main="$(sed -n '1s/^worktree //p' <<< "$worktrees")"

# Print the first ignored file that the main checkout does not also have.
# An ignored directory counts as build output.
only_here() {
  local file
  while IFS= read -r -d '' file; do
    [[ "$file" == '!! '* ]] || continue
    file="${file:3}"
    [[ "$file" == */ || "${file##*/}" == .DS_Store ]] && continue
    $move && [[ "$file" == local.properties ]] && continue
    cmp -s "$1/$file" "$main/$file" || { printf '%s' "$file"; return; }
  done < <(git -C "$1" status --porcelain --ignored -z)
}

# GitHub finds a pull request by the branch that the worktree pushed.
is_finished() {
  local heads state=merged
  # The closed state of gh includes merged.
  if $3; then state=closed; fi
  heads="$(gh pr list --state "$state" --head "$1" --json headRefOid --jq '.[].headRefOid' < /dev/null)" ||
    { printf 'Cannot read pull requests with gh. Stopped.\n' >&2; exit 1; }
  grep -qxF "$2" <<< "$heads"
}

# Print why a lock must stay. A headless Claude session leaves its lock behind.
# A sandbox hides other processes, so a session record also counts as open.
lock_in_use() {
  local path="$1" pid sessions="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/sessions"
  pid="$(sed -nE 's/^claude (agent|session) .*\(pid ([0-9]+).*/\2/p' <<< "$2")"
  if [[ -z "$pid" ]]; then
    printf 'locked, but not by a Claude session'
  elif ps -p "$pid" > /dev/null 2>&1 || [[ -e "$sessions/$pid.json" ]] ||
    grep -qsF -e "\"cwd\":\"$path\"" -e "\"cwd\":\"$path/" "$sessions"/*.json; then
    printf 'locked, its session is still open'
  fi
}

# An Android main checkout has no local.properties, so the file of a worktree can move there.
can_move() {
  [[ -f "$1/local.properties" && ! -e "$main/local.properties" && ! -L "$main/local.properties" ]] &&
    git -C "$1" check-ignore -q local.properties && git -C "$main" check-ignore -q local.properties
}

# The file can hold secrets, and noclobber never writes over one.
save_properties() {
  (umask 077; set -o noclobber; cat "$1/local.properties" > "$main/local.properties") &&
    cmp -s "$1/local.properties" "$main/local.properties"
}

clean() {
  local path="$1" head="$2" branch="$3" locked="$4" reason="$5" keep="" file move=false
  if [[ ! -d "$path" ]]; then
    keep="folder is missing, run git worktree prune"
  elif [[ "$path" == "$here" ]]; then
    keep="this session runs here"
  elif [[ -n "$(git -C "$path" status --porcelain)" ]]; then
    keep="uncommitted files"
  elif [[ -z "$branch" ]] || ! is_finished "$branch" "$head" "$locked"; then
    keep="no merged pull request for its last commit"
    if $locked; then keep="no merged or closed pull request for its last commit"; fi
  else
    if $save && can_move "$path"; then move=true; fi
    file="$(only_here "$path")"
    if [[ -n "$file" ]]; then
      keep="ignored file exists only here: $file"
    elif $locked && ! $closed; then
      keep="locked, run again with --closed"
    elif $locked; then
      keep="$(lock_in_use "$path" "$reason")"
    fi
  fi
  if [[ -z "$keep" ]] && $move; then
    if $dry_run; then
      printf 'would save    %s\n' "$main/local.properties"
    elif save_properties "$path"; then
      printf 'saved         %s\n' "$main/local.properties"
    else
      keep="cannot save local.properties to the main checkout"
    fi
  fi
  if [[ -n "$keep" ]]; then
    printf 'kept          %s: %s\n' "$path" "$keep"
    return
  fi
  if $dry_run; then
    printf 'would remove  %s\n' "$path"
    return
  fi
  if { $locked && ! git_retry worktree unlock "$path"; } || ! git_retry worktree remove "$path"; then
    printf 'kept          %s: git cannot remove it: %s\n' "$path" "$GIT_ERROR"
    return
  fi
  printf 'removed       %s\n' "$path"
  delete_branch "$here" "$branch" || printf 'kept          branch %s: %s\n' "$branch" "$GIT_ERROR"
}

path=""
while IFS= read -r line; do
  case "$line" in
    "worktree "*) path="${line#worktree }"; head=""; branch=""; locked=false; reason="" ;;
    "HEAD "*) head="${line#HEAD }" ;;
    "branch "*) branch="${line#branch refs/heads/}" ;;
    locked*) locked=true; reason="${line#locked}"; reason="${reason# }" ;;
    "")
      [[ -z "$path" || "$path" == "$main" || ( -n "$only" && "$branch" != "$only" ) ]] || clean "$path" "$head" "$branch" "$locked" "$reason"
      path=""
      ;;
  esac
done <<< "$worktrees"$'\n'
