# shellcheck shell=bash
# Git helpers for scripts that share a clone with other sessions. Source this file.

GIT_LOCK_LASTS=""

# Run git without output, and try again while another process holds a lock. On failure, set GIT_ERROR.
git_retry() {
  # The last argument names the target, so one lasting lock costs one wait for all targets.
  local try out code kind="${*:1:$#-1}"
  # The Claude sandbox holds a placeholder on .git/config.lock while a sandboxed command runs, so this lock can last long.
  for try in {1..60}; do
    code=0
    out="$(LC_ALL=C git "$@" 2>&1)" || code=$?
    if (( ! code )); then
      [[ "$GIT_LOCK_LASTS" != "$kind" ]] || GIT_LOCK_LASTS=""
      return 0
    fi
    case "$out" in
      # A name conflict between two refs stays, so a second try cannot pass.
      *"cannot lock ref"*"exists; cannot create"*) break ;;
      # No other process holds a lock that git cannot create.
      *"cannot lock ref"*".lock': Permission denied"* | *"cannot lock ref"*".lock': Read-only file system"*) break ;;
      *"could not lock"* | *"cannot lock ref"* | *"incorrect old value provided"* | \
        *"Unable to create '"*".lock': File exists"*) ;;
      *) break ;;
    esac
    [[ "$GIT_LOCK_LASTS" != "$kind" ]] || break
    if (( try < 60 )); then sleep "${GIT_RETRY_SECONDS:-1}"; else GIT_LOCK_LASTS="$kind"; fi
  done
  # A remote URL can hold a token.
  out="$(LC_ALL=C sed -E 's#//[^/[:space:]]*@#//#g' <<< "$out")"
  GIT_ERROR="$(grep -m1 -E '^(error|fatal):' <<< "$out" || tail -n 1 <<< "$out")"
  return "$code"
}

# git branch -D exits 0 when a lock stops it from removing the config section.
delete_branch() {
  local dir="$1" branch="$2" key
  git_retry -C "$dir" branch -D -- "$branch" || return
  while IFS= read -r key; do
    [[ "${key%.*}" == "branch.$branch" ]] || continue
    git_retry -C "$dir" config --remove-section "branch.$branch" || return
    break
  done < <(git -C "$dir" config --local --name-only --list)
}

is_clone_of() {
  local url name pattern='^(https://([^/@]*@)?github\.com/|git@github\.com:|ssh://git@github\.com/)(.+)$'
  url="$(git -C "$1" config remote.origin.url)" || return 1
  url="$(LC_ALL=C tr '[:upper:]' '[:lower:]' <<< "$url")"
  name="$(LC_ALL=C tr '[:upper:]' '[:lower:]' <<< "$2")"
  url="${url%/}"
  url="${url%.git}"
  [[ "$url" =~ $pattern && "${BASH_REMATCH[3]}" == "$name" ]]
}
