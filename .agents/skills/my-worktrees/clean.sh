#!/usr/bin/env bash
# Remove worktrees whose pull request is merged. Keep each one that holds work.
set -euo pipefail

dry_run=false
closed=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=true ;;
    --closed) closed=true ;;
    *) printf 'Usage: clean.sh [--dry-run] [--closed]\n' >&2; exit 2 ;;
  esac
done

here="$(git rev-parse --show-toplevel)"
worktrees="$(git worktree list --porcelain)"
main="$(sed -n '1s/^worktree //p' <<< "$worktrees")"

# Print the first ignored file that the main checkout does not also have.
# An ignored directory counts as build output.
only_here() {
  local file
  while IFS= read -r file; do
    [[ "$file" == */ || "${file##*/}" == .DS_Store ]] && continue
    cmp -s "$1/$file" "$main/$file" || { printf '%s' "$file"; return; }
  done < <(git -C "$1" status --porcelain --ignored | sed -n 's/^!! //p')
}

# GitHub finds a pull request by the branch that the worktree pushed.
is_merged() {
  local heads
  heads="$(gh pr list --state merged --head "$1" --json headRefOid --jq '.[].headRefOid' < /dev/null)" ||
    { printf 'Cannot read pull requests with gh. Stopped.\n' >&2; exit 1; }
  grep -qxF "$2" <<< "$heads"
}

clean() {
  local path="$1" head="$2" branch="$3" locked="$4" keep="" file
  if [[ ! -d "$path" ]]; then
    keep="folder is missing, run git worktree prune"
  elif [[ "$path" == "$here" ]]; then
    keep="this session runs here"
  elif [[ -n "$(git -C "$path" status --porcelain)" ]]; then
    keep="uncommitted files"
  elif [[ -z "$branch" ]] || ! is_merged "$branch" "$head"; then
    keep="no merged pull request for its last commit"
  else
    file="$(only_here "$path")"
    if [[ -n "$file" ]]; then
      keep="ignored file exists only here: $file"
    elif $locked && ! $closed; then
      keep="locked, its session can still be open"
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
  if $locked; then git worktree unlock "$path"; fi
  git worktree remove "$path"
  git branch --quiet -D "$branch"
  printf 'removed       %s\n' "$path"
}

path=""
while IFS= read -r line; do
  case "$line" in
    "worktree "*) path="${line#worktree }"; head=""; branch=""; locked=false ;;
    "HEAD "*) head="${line#HEAD }" ;;
    "branch "*) branch="${line#branch refs/heads/}" ;;
    locked*) locked=true ;;
    "")
      [[ -z "$path" || "$path" == "$main" ]] || clean "$path" "$head" "$branch" "$locked"
      path=""
      ;;
  esac
done <<< "$worktrees"$'\n'
