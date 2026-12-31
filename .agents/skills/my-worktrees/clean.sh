#!/usr/bin/env bash
# Remove worktrees whose pull request is merged. Keep each one that holds work.
# With --closed, also take a locked one whose session ended and whose pull request
# is merged or closed.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/git-lib.sh"

dry_run=false
closed=false
only=""
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=true ;;
    --closed) closed=true ;;
    --branch=?*) only="${arg#--branch=}" ;;
    *) printf 'Usage: clean.sh [--dry-run] [--closed] [--branch=NAME]\n' >&2; exit 2 ;;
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
# It can also refuse a signal, so only "No such process" shows that a process ended.
lock_in_use() {
  local path="$1" pid sessions="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/sessions"
  pid="$(sed -nE 's/^claude (agent|session) .*\(pid ([0-9]+).*/\2/p' <<< "$2")"
  if [[ -z "$pid" ]]; then
    printf 'locked, but not by a Claude session'
  elif [[ "$(LC_ALL=C; kill -0 "$pid" 2>&1)" != *'No such process'* ]] || [[ -e "$sessions/$pid.json" ]] ||
    grep -qsF -e "\"cwd\":\"$path\"" -e "\"cwd\":\"$path/" "$sessions"/*.json; then
    printf 'locked, its session is still open'
  fi
}

clean() {
  local path="$1" head="$2" branch="$3" locked="$4" reason="$5" keep="" file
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
    file="$(only_here "$path")"
    if [[ -n "$file" ]]; then
      keep="ignored file exists only here: $file"
    elif $locked && ! $closed; then
      keep="locked, run again with --closed"
    elif $locked; then
      keep="$(lock_in_use "$path" "$reason")"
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
