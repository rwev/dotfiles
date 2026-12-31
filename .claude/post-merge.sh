#!/usr/bin/env bash
# Clean up after a merged pull request. See usage below.
set -euo pipefail

WORKSPACE_DIR="${CLAUDE_WORKSPACE_DIR:-/workspace}"
SESSIONS_DIR="${CLAUDE_SESSIONS_DIR:-/workspace/claude-sessions}"

usage() {
  cat <<'USAGE'
Usage:
  post-merge.sh --repo owner/name --pr N [--dry-run]

Run it after pull request N is merged. It removes the local worktree and branch
of the pull request, marks its session metadata as merged, checks its issues,
changes the base of a stacked pull request, and tests each open pull request for
conflicts. It never merges, pushes, or deletes a remote branch.
It also cleans up a lost run: the status is running, and its lock file is free.
When another process holds a Git lock, the fetch and the removal wait for it,
up to about one minute.

Options:
  --dry-run   Change nothing, and print what a real run would do.

Exit codes:
  0   RESULT=OK. Nothing needs the parent.
  10  RESULT=NEEDS_PARENT. There is a conflict or an ANOMALY line.
  1   Usage or script error.

Environment:
  CLAUDE_SESSIONS_DIR    Metadata (default: /workspace/claude-sessions).
  CLAUDE_WORKSPACE_DIR   Parent of the checkouts (default: /workspace).
  GIT_RETRY_SECONDS      Wait between two tries on a Git lock (default: 1).
USAGE
}

# GitHub's closing references also hold an issue that the body says it does not close.
# A wrong reopen is worse than a missed one, so no phrase that keeps an issue open crosses a line break,
# except where a line ends on the negation itself.
read -r -d '' ISSUE_SETS <<'JQ' || true
($repo | gsub("\\."; "\\.")) as $r
| "[^\\S\\n]" as $sp
| "(?<![A-Za-z0-9_./-])(?:(?:\($r))?#|https://github\\.com/\($r)/issues/)[0-9]+\\b" as $ref
| "\($ref)(?:(?:\($sp)*,\($sp)*|\($sp)+)(?:(?:and|or)\($sp)+)?\($ref))*" as $refs
| "(?:close[sd]?|closing|fix(?:e[sd]|ing)?|resolve[sd]?|resolving)" as $verb
| "(?:\\b(?:not|never|without|cannot)|n['’]t)" as $not
| "(?:\($sp)+|-)" as $gap
| "\($not)\($gap)(?:(?!and\\b|but\\b|only\\b)\\w+\($gap)){0,2}?\($verb):?\($sp)+(?:issues?\($sp)+)?\($refs)" as $deny
| "\\b(?:leav(?:es?|ing)|keep(?:s|ing)?)\($sp)+(?:issues?\($sp)+)?\($refs)\($sp)+open\\b" as $leave
| "\($refs)\($sp)+(?:(?:is|are)\($sp)+still|(?:(?:will|must|should)\($sp)+)?(?:stays?|remains?))\($sp)+open\\b" as $stay
| "\($deny)|\($leave)|\($stay)" as $keep
| def refnums: [.[] | match($ref; "ig").string | match("[0-9]+$").string | tonumber] | unique;
  (.body // "" | gsub("\r\n?"; "\n") | gsub("```[\\s\\S]*?```|`[^`\\n]*`|<!--[\\s\\S]*?-->"; "\n\n")
    | gsub("(?<head>(?i:\($not)(?:\($sp)+(?:yet|auto|fully|automatically))?(?:\($gap)\($verb))?))\($sp)*\\n\($sp)*(?=[a-z#])"; "\(.head) ")
    | gsub("[*_]"; "")) as $text
| ([$text | gsub($deny; " "; "i") | match("\\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\\s+\($ref)"; "ig").string] | refnums) as $closes
| ([$text | match($keep; "ig").string] | refnums) as $keeps
| [.closingIssuesReferences[]? | select(.url | ascii_downcase | startswith("https://github.com/\($repo)/issues/")) | .number] as $linked
| {closed: (($linked + $closes | unique) - $keeps), open: ($keeps - $closes), both: ($closes - ($closes - $keeps))}
JQ

CLOSER_QUERY='query($owner:String!,$name:String!,$issue:Int!){repository(owner:$owner,name:$name){issue(number:$issue){
  state timelineItems(itemTypes:[CLOSED_EVENT],last:1){nodes{... on ClosedEvent{closer{__typename
    ... on PullRequest{number} ... on Commit{associatedPullRequests(first:5){nodes{number}}}}}}}}}}'

die() { printf '%s\n' "$*" >&2; exit 1; }
say() { printf '%-10s%s\n' "$1" "$2"; }
anomaly() { say ANOMALY "$1"; RESULT=10; }

REPO="" PR="" DRY_RUN=false RESULT=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --dry-run) DRY_RUN=true; shift; continue ;;
    --repo|--pr) [[ -n "${2:-}" ]] || die "$1 needs a value" ;;
    *) usage >&2; die "Unknown argument: $1" ;;
  esac
  case "$1" in
    --repo) REPO="$2" ;;
    --pr) PR="$2" ;;
  esac
  shift 2
done

missing=""
[[ $OSTYPE == linux* ]] || missing+=", Linux"
(( BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] >= 404 )) || missing+=", Bash 4.4 or newer"
command -v flock > /dev/null || missing+=", flock"
[[ -z "$missing" ]] || die "post-merge.sh runs only on Linux. Missing: ${missing#, }"

SKILL_DIR="$(dirname "$(realpath "$0")")/../.agents/skills/my-worktrees"
CLEAN="$SKILL_DIR/clean.sh"
. "$SKILL_DIR/git-lib.sh"

[[ -n "$REPO" && -n "$PR" ]] || { usage >&2; die "Give --repo and --pr"; }
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "Invalid repo: $REPO"
[[ "$PR" =~ ^[1-9][0-9]*$ ]] || die "Invalid pull request number: $PR"
if $DRY_RUN; then export GIT_OPTIONAL_LOCKS=0; fi

BASE_DIR="$WORKSPACE_DIR/${REPO#*/}"
[[ -e "$BASE_DIR/.git" ]] || die "No clone at $BASE_DIR"
BASE_DIR="$(git -C "$BASE_DIR" rev-parse --show-toplevel)"
is_clone_of "$BASE_DIR" "$REPO" || die "$BASE_DIR is not a clone of $REPO"

pr="$(gh pr view "$PR" -R "$REPO" --json state,mergedAt,url,body,headRefName,headRefOid,baseRefName,isCrossRepository,closingIssuesReferences)" ||
  die "Cannot read pull request #$PR with gh"
pr_get() { jq -r "$1" <<< "$pr"; }
[[ "$(pr_get .state)" == MERGED ]] || die "Pull request #$PR is not merged"
DEFAULT="$(gh api "repos/$REPO" --jq .default_branch)" && [[ -n "$DEFAULT" ]] ||
  die "Cannot read the default branch with gh"
PR_URL="$(pr_get .url)"
HEAD_BRANCH="$(pr_get .headRefName)"
HEAD_OID="$(pr_get .headRefOid)"
BASE_BRANCH="$(pr_get .baseRefName)"
# A fork's head, or one named like the default branch, is not the local branch of that name.
OWN_BRANCH=false
[[ "$(pr_get .isCrossRepository)" != false || "$HEAD_BRANCH" == "$DEFAULT" ]] || OWN_BRANCH=true
issues="$(jq -c --arg repo "${REPO,,}" "$ISSUE_SETS" <<< "$pr")" || die "Cannot read the issues of the pull request"

# GitHub closes the linked issues a few seconds after the merge.
wait_seconds="$(pr_get '[(.mergedAt | fromdate) + 30 - now | ceil, 30] | min')"
(( wait_seconds <= 0 )) || sleep "$wait_seconds"

say PR "$REPO#$PR merged into $BASE_BRANCH ($HEAD_BRANCH)"
[[ "$BASE_BRANCH" == "$DEFAULT" ]] || anomaly "merged into $BASE_BRANCH, not into $DEFAULT"

open="$(gh pr list -R "$REPO" --state open --limit 1000 --json number,headRefOid,baseRefName,isCrossRepository \
  --jq '.[] | "\(.number) \(.headRefOid) \(.isCrossRepository) \(.baseRefName)"')" ||
  { anomaly "cannot list the open pull requests"; open=""; }
OPEN=()
[[ -z "$open" ]] || mapfile -t OPEN <<< "$open"

if ! $DRY_RUN; then
  git_retry -C "$BASE_DIR" fetch --quiet --prune origin || anomaly "cannot fetch origin: $GIT_ERROR"
fi

# Fetched and merged objects go here, so that a dry run sees new commits and leaves the clone as it is.
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT
OBJECTS="$(git -C "$BASE_DIR" rev-parse --path-format=absolute --git-path objects)"
scratch_git() {
  GIT_OBJECT_DIRECTORY="$SCRATCH" GIT_ALTERNATE_OBJECT_DIRECTORIES="$OBJECTS" git -C "$BASE_DIR" "$@"
}
# Read the tip before the fetch, so that the fetch holds it even when the branch moves.
TIP="$(git -C "$BASE_DIR" ls-remote origin "refs/heads/$DEFAULT" | cut -f1)" || TIP=""
refs=("refs/heads/$DEFAULT" "refs/pull/$PR/head")
for row in "${OPEN[@]}"; do refs+=("refs/pull/${row%% *}/head"); done
scratch_git fetch --quiet --refmap= --no-tags --no-write-fetch-head --no-auto-maintenance origin "${refs[@]}" ||
  anomaly "cannot fetch the pull request commits"

# A real run holds the lock of the runner until it ends. A dry run creates no lock file.
declare -A HELD=()
take_lock() {
  local fd new=""
  if $DRY_RUN; then
    [[ ! -e "$1" ]] || flock -n -s "$1" true
  elif [[ -z "${HELD[$1]:-}" ]]; then
    [[ -e "$1" ]] || new=1
    exec {fd}>> "$1" && flock -n "$fd" || return
    [[ -z "$new" ]] || echo post-merge >&"$fd"
    HELD[$1]=1
  fi
}

# A lock file that this script made has a mark, and says nothing about an earlier run.
run_ended() { [[ -e "$1" && ! -s "$1" ]] && take_lock "$1"; }

# The runner names its lock after the issue, whatever the metadata file is called.
lock_of() {
  jq -r --arg dir "$SESSIONS_DIR" --arg fallback "${1%.json}.lock" '(.issue // .issue_number | tostring) as $n
    | if $n | test("^[0-9]+$") then "\($dir)/\(.repo | strings | sub("/"; "--"))-\($n).lock" else $fallback end' "$1"
}

METAS=() KEEP=""
for file in "$SESSIONS_DIR"/*.json; do
  [[ -f "$file" && "$file" != *-run.json ]] || continue
  code=0
  jq -e --arg repo "${REPO,,}" --arg url "${PR_URL,,}" --argjson issues "$issues" '
    objects | select((.repo | strings | ascii_downcase) == $repo)
    | if (.pr_url // "") != "" then (.pr_url | strings | ascii_downcase) == $url
      else (.issue // .issue_number | tostring) as $n | any($issues.closed[]; tostring == $n) end
  ' "$file" > /dev/null 2>&1 || code=$?
  if (( code )); then
    (( code == 1 || code == 4 )) || printf 'Warning: cannot read %s\n' "$file" >&2
    continue
  fi
  lock="$(lock_of "$file")"
  reason=""
  status="$(jq -r '.status // empty' "$file")"
  # A run with no lock file is not known to have ended, so make no file for it.
  if [[ "$status" == running && ! -e "$lock" ]]; then
    reason="its session is running"
  elif ! take_lock "$lock"; then
    reason="a run holds its lock"
  else
    status="$(jq -r '.status // empty' "$file")"
    [[ "$status" != merged ]] || continue
    [[ "$status" != running || ! -s "$lock" ]] || reason="its session is running"
  fi
  if [[ -n "$reason" ]]; then
    anomaly "meta ${file##*/} not written, $reason"
    KEEP="$reason"
  else
    METAS+=("$file")
  fi
done

# Set reason when the worktree is in use. clean.sh checks that only for a locked one.
# Not a command substitution, which would drop the locks that run_ended takes.
in_use() {
  local cwd file
  while IFS= read -r cwd; do
    [[ "$cwd/" != "$1/"* ]] || { reason='a process runs there'; return; }
  done < <(readlink /proc/[0-9]*/cwd 2> /dev/null)
  for file in "$SESSIONS_DIR"/*.json; do
    if jq -e --arg path "$1" '.status == "running" and ((.worktree // "") | . == $path or startswith($path + "/"))' \
      "$file" > /dev/null 2>&1; then
      run_ended "$(lock_of "$file")" || { reason='a running session uses it'; return; }
    fi
  done
}

if $OWN_BRANCH; then
  listing="$(git -C "$BASE_DIR" worktree list --porcelain)"
  main="" path="" WORKTREES=()
  while IFS= read -r line; do
    case "$line" in
      "worktree "*) path="${line#worktree }"; main="${main:-$path}" ;;
      "branch refs/heads/$HEAD_BRANCH") WORKTREES+=("$path") ;;
    esac
  done <<< "$listing"

  if [[ "${WORKTREES[0]:-}" == "$main" ]]; then
    anomaly "kept branch $HEAD_BRANCH: the main checkout is on it"
  elif (( ${#WORKTREES[@]} )); then
    reason="$KEEP"
    for path in "${WORKTREES[@]}"; do [[ -n "$reason" ]] || in_use "$path"; done
    if [[ -n "$reason" ]]; then
      anomaly "kept ${WORKTREES[0]}: $reason"
    else
      clean_args=(--closed --branch="$HEAD_BRANCH" --save-local-properties)
      if $DRY_RUN; then clean_args+=(--dry-run); fi
      code=0
      out="$(cd "$BASE_DIR" && bash "$CLEAN" "${clean_args[@]}")" || code=$?
      while IFS= read -r line; do
        case "$line" in
          "kept          "*) anomaly "kept ${line:14}" ;;
          ?*) printf '%s\n' "$line" ;;
        esac
      done <<< "$out"
      (( code == 0 )) || anomaly "cannot remove the worktree, clean.sh ended with $code"
    fi
  elif git -C "$BASE_DIR" show-ref --verify --quiet "refs/heads/$HEAD_BRANCH"; then
    # A squash merge defeats git branch -d, so compare with the head of the pull request.
    if [[ -n "$KEEP" ]]; then
      anomaly "kept branch $HEAD_BRANCH: $KEEP"
    elif ! scratch_git merge-base --is-ancestor "refs/heads/$HEAD_BRANCH" "$HEAD_OID" 2> /dev/null; then
      anomaly "kept branch $HEAD_BRANCH: its tip is not in the pull request"
    elif $DRY_RUN; then
      printf 'would remove  branch %s\n' "$HEAD_BRANCH"
    elif delete_branch "$BASE_DIR" "$HEAD_BRANCH"; then
      printf 'removed       branch %s\n' "$HEAD_BRANCH"
    else
      anomaly "kept branch $HEAD_BRANCH: $GIT_ERROR"
    fi
  fi
fi

for file in "${METAS[@]}"; do
  if $DRY_RUN; then
    say meta "${file##*/} would become merged"
    continue
  fi
  tmp=""
  if tmp="$(mktemp "$file.tmp.XXXXXX")" &&
    jq --arg url "$PR_URL" '. + {status: "merged", note: "Merged \($url)", pr_url: $url, updated_at: (now | todate), post_merge: true}' \
      "$file" > "$tmp" && mv "$tmp" "$file"; then
    say meta "${file##*/} merged"
  else
    [[ -z "$tmp" ]] || rm -f "$tmp"
    anomaly "meta ${file##*/}: cannot write it"
  fi
done

mapfile -t rows < <(jq -r '("closed", "open", "both") as $set | .[$set][] | "\($set) \(.)"' <<< "$issues")
for row in "${rows[@]}"; do
  read -r kind number <<< "$row"
  if [[ "$kind" == both ]]; then
    anomaly "issue #$number: the pull request says both that it closes it and that it stays open"
    continue
  fi
  found="$(gh api graphql -f query="$CLOSER_QUERY" -f owner="${REPO%/*}" -f name="${REPO#*/}" -F issue="$number" |
    jq -r --argjson pr "$PR" '.data.repository.issue
      | "\(.state) \([.timelineItems.nodes[].closer // empty | .number, .associatedPullRequests.nodes[]?.number] | any(. == $pr))"')" ||
    found=""
  # A person who closed the issue leaves no closer, so only a close by this pull request is undone.
  case "$kind $found" in
    "closed CLOSED "*) say issue "#$number closed" ;;
    "closed OPEN "*) anomaly "issue #$number is still open, but the pull request closes it" ;;
    "open OPEN "*) say issue "#$number open, as the pull request says" ;;
    "open CLOSED false") say issue "#$number closed, not by this pull request" ;;
    "open CLOSED true")
      if $DRY_RUN; then
        say issue "#$number would reopen, the pull request says that it stays open"
      elif gh issue reopen "$number" -R "$REPO" \
        --comment "Reopened: pull request #$PR says that this issue stays open, but its merge closed it." > /dev/null; then
        say issue "#$number reopened, the pull request says that it stays open"
      else
        anomaly "issue #$number: cannot reopen it"
      fi ;;
    *) anomaly "issue #$number: cannot read it" ;;
  esac
done

# GitHub usually does this itself when it deletes the merged branch.
if $OWN_BRANCH; then
  for row in "${OPEN[@]}"; do
    read -r number _ fork base <<< "$row"
    [[ "$fork" == false && "$base" == "$HEAD_BRANCH" ]] || continue
    if $DRY_RUN; then
      say stacked "#$number would change base $HEAD_BRANCH -> $BASE_BRANCH"
    elif gh pr edit "$number" -R "$REPO" --base "$BASE_BRANCH" > /dev/null; then
      say stacked "#$number base $HEAD_BRANCH -> $BASE_BRANCH"
    else
      anomaly "stacked #$number: cannot change its base"
    fi
  done
fi

for row in "${OPEN[@]}"; do
  read -r number head _ <<< "$row"
  # merge-tree also exits 1 for a missing commit, which is not a conflict.
  if ! scratch_git cat-file -e "$TIP^{commit}" 2> /dev/null ||
    ! scratch_git cat-file -e "$head^{commit}" 2> /dev/null; then
    anomaly "merge #$number: a commit is missing"
    continue
  fi
  code=0
  out="$(scratch_git merge-tree --write-tree --name-only --no-messages "$TIP" "$head")" || code=$?
  case "$code" in
    0) say merge "#$number CLEAN" ;;
    1)
      mapfile -t files <<< "$out"
      printf -v list '%s, ' "${files[@]:1}"
      say merge "#$number CONFLICT ${list%, }"
      RESULT=10 ;;
    *) anomaly "merge #$number: git merge-tree failed" ;;
  esac
done

if (( RESULT )); then echo RESULT=NEEDS_PARENT; else echo RESULT=OK; fi
exit "$RESULT"
