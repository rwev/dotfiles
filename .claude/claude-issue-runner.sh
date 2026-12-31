#!/usr/bin/env bash
# Run /my-pickup-ticket headless on one GitHub issue. See usage below.
set -euo pipefail

CLAUDE_BIN="${CLAUDE_BIN:-$HOME/.local/bin/claude}"
WORKSPACE_DIR="${CLAUDE_WORKSPACE_DIR:-/workspace}"
SESSIONS_DIR="${CLAUDE_SESSIONS_DIR:-/workspace/claude-sessions}"
export CLAUDE_CODE_SUBAGENT_MODEL="${CLAUDE_CODE_SUBAGENT_MODEL:-sonnet}"

usage() {
  cat <<'USAGE'
Usage:
  claude-issue-runner.sh --repo owner/name --issue N [options]
  claude-issue-runner.sh --resume <meta.json> [options]

Options:
  --model NAME              Default: opus. A resume keeps the saved model.
  --effort LEVEL            Default: high. A resume keeps the saved effort.
  --instructions TEXT       Steer the run. Also --instructions-file PATH.
  --answers TEXT            Answer the open questions. Also --answers-file PATH.
                            Needs --resume.

Exit codes:
  0   Done. A pull request is open, or was merged during the run. Or the ticket
      needed none (no PR_URL).
  20  Needs input, or stopped without an open pull request.
  42  Usage limit. Resume after the reset time in the output.
  1   Error, or the run was interrupted.

Jobs without a ticket:
  A fresh run needs --issue. For a job without a ticket, create an issue first and put
  the job in it. Claude posts its result as a comment and ends with
  NO_PULL_REQUEST:. The runner then exits 0 with no PR_URL. Never start Claude
  with your own wrapper.

Questions:
  1. Claude stops with an OPEN_QUESTIONS: section. The script prints it in full
     and saves it to <meta-stem>-questions.md. The metadata status is
     needs_input, and questions_file holds the path. The exit code is 20.
  2. Send the questions to the user verbatim.
  3. Run again with --resume <meta.json> --answers "...". The same session gets
     the answers, finishes the plan, and continues.

Environment:
  CLAUDE_SESSIONS_DIR         Metadata and logs (default: /workspace/claude-sessions).
  CLAUDE_WORKSPACE_DIR        Parent of the checkouts (default: /workspace).
  CLAUDE_BIN                  Claude CLI (default: ~/.local/bin/claude).
  CLAUDE_CODE_SUBAGENT_MODEL  Subagent model (default: sonnet).
  GIT_RETRY_SECONDS           Wait before a retry on a Git lock (default: 1).
USAGE
}

# Sessions from before OPEN_QUESTIONS were told to print CRITICAL_BLOCKER.
MARKER='(^|\n)[\s#*>_`-]*(OPEN_QUESTIONS|CRITICAL_BLOCKER)\b'
NO_PR_MARKER='(^|\n)[\s#*>_`-]*NO_PULL_REQUEST:'

die() { printf '%s\n' "$*" >&2; exit 1; }

REPO="" ISSUE="" MODEL="" EFFORT="" RESUME_META=""
INSTRUCTIONS="" ANSWERS="" QUESTIONS="" SESSION_ID="" WORKTREE=""
STATUS="" CLAUDE_PID="" CLAUDE_EXIT=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --repo|--issue|--model|--effort|--resume|--instructions|--instructions-file|--answers|--answers-file)
      [[ -n "${2:-}" ]] || die "$1 needs a value" ;;
    *) usage >&2; die "Unknown argument: $1" ;;
  esac
  case "$1" in
    --repo) REPO="$2" ;;
    --issue) ISSUE="$2" ;;
    --model) MODEL="$2" ;;
    --effort) EFFORT="$2" ;;
    --resume) RESUME_META="$2" ;;
    --instructions) INSTRUCTIONS="$2" ;;
    --instructions-file) INSTRUCTIONS="$(cat -- "$2")" ;;
    --answers) ANSWERS="$2" ;;
    --answers-file) ANSWERS="$(cat -- "$2")"; [[ -n "$ANSWERS" ]] || die "Answers file is empty: $2" ;;
  esac
  shift 2
done

missing=""
[[ $OSTYPE == linux* ]] || missing+=", Linux"
(( BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] >= 404 )) || missing+=", Bash 4.4 or newer"
command -v flock > /dev/null || missing+=", flock"
[[ -z "$missing" ]] || die "claude-issue-runner.sh runs only on Linux. Missing: ${missing#, }"

# shellcheck source=../.agents/skills/my-worktrees/git-lib.sh
. "$(dirname "$(realpath "$0")")/../.agents/skills/my-worktrees/git-lib.sh"

meta_get() { jq -r "$1 // empty" "$META_FILE"; }

if [[ -n "$RESUME_META" ]]; then
  [[ -z "$REPO$ISSUE" ]] || die "--resume reads the repo and the issue from the metadata"
  META_FILE="$(realpath -e -- "$RESUME_META")" || die "Metadata not found: $RESUME_META"
  jq -e 'type == "object"' "$META_FILE" >/dev/null 2>&1 || die "Metadata is not a JSON object: $META_FILE"
  REPO="$(meta_get .repo)"
  ISSUE="$(meta_get '.issue // .issue_number')"
else
  [[ -z "$REPO" || -n "$ISSUE" ]] ||
    die "Give --issue. For a job without a ticket, create an issue first with gh issue create."
  [[ -n "$REPO" && -n "$ISSUE" ]] || { usage >&2; die "Give --repo and --issue, or --resume"; }
  [[ -z "$ANSWERS" ]] || die "--answers needs --resume"
fi
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "Invalid repo: $REPO"
[[ "$ISSUE" =~ ^[0-9]+$ ]] || die "Invalid issue number: $ISSUE"

mkdir -p "$SESSIONS_DIR"
ISSUE_URL="https://github.com/$REPO/issues/$ISSUE"
BASE_DIR="$WORKSPACE_DIR/${REPO#*/}"
STEM="$(cd "$SESSIONS_DIR" && pwd)/${REPO/\//--}-$ISSUE"
RUN_STEM="$STEM-$(date -u +%Y%m%dT%H%M%S.%3NZ)"
[[ -n "$RESUME_META" ]] || META_FILE="$STEM.json"
QUESTIONS_FILE="${META_FILE%.json}-questions.md"

exec 9>"$STEM.lock"
flock -w 2 9 || die "Another run holds the lock for $REPO#$ISSUE"

if [[ -n "$RESUME_META" ]]; then
  SESSION_ID="$(meta_get .session_id)"
  [[ -n "$SESSION_ID" ]] || die "Metadata has no session_id: $META_FILE"
  WORKTREE="$(meta_get .worktree)"
  MODEL="${MODEL:-$(meta_get .model)}"
  EFFORT="${EFFORT:-$(meta_get .effort)}"
  saved_questions="$(meta_get .questions_file)"
  [[ ! -f "$saved_questions" ]] || QUESTIONS="$(cat -- "$saved_questions")"
fi
MODEL="${MODEL:-opus}"
EFFORT="${EFFORT:-high}"

new_session_id() { cat /proc/sys/kernel/random/uuid; }

# /my-pickup-ticket makes the worktree itself, so read it from the transcript.
find_worktree() {
  local file dir dirs
  for file in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/projects/*/"$SESSION_ID.jsonl"; do
    [[ -f "$file" ]] || continue
    dirs="$(jq -Rr 'fromjson? | .cwd? // empty' "$file" | tac | awk '!seen[$0]++')"
    while IFS= read -r dir; do
      [[ -d "$dir" ]] || continue
      [[ "$(git_dir "$dir" --git-common-dir)" == "$(git_dir "$BASE_DIR" --git-common-dir)" ]] || continue
      [[ "$(git_dir "$dir" --git-dir)" != "$(git_dir "$dir" --git-common-dir)" ]] || continue
      git -C "$dir" rev-parse --show-toplevel
      return
    done <<< "$dirs"
  done
}

git_dir() { git -C "$1" rev-parse --path-format=absolute "$2" 2>/dev/null || true; }

# Usage: save_meta <status> <note> [extra JSON object]
save_meta() {
  local old found tmp
  found="$(find_worktree)"
  WORKTREE="${found:-$WORKTREE}"
  old="$(jq -ce 'select(type == "object")' "$META_FILE" 2>/dev/null)" || old='{}'
  tmp="$(mktemp "$META_FILE.tmp.XXXXXX")"
  jq -n --argjson old "$old" --argjson extra "${3:-"{}"}" \
    --arg repo "$REPO" --argjson issue "$ISSUE" --arg session_id "$SESSION_ID" \
    --arg status "$1" --arg note "$2" --arg model "$MODEL" --arg effort "$EFFORT" \
    --arg worktree "$WORKTREE" --arg run_log "$RUN_STEM-run.json" '
      ($old | del(.questions_file, .post_merge)) + {$repo, $issue, $session_id, $status, $note, $model, $effort, $run_log,
        updated_at: (now | todate)}
      + (if $worktree == "" then {} else {$worktree} end) + $extra | del(.pr_url | nulls)' > "$tmp"
  mv "$tmp" "$META_FILE"
  STATUS="$1"
}

stop_claude() {
  local _
  kill -TERM "$CLAUDE_PID" 2>/dev/null || return 0
  for _ in {1..20}; do
    kill -0 "$CLAUDE_PID" 2>/dev/null || return 0
    sleep 0.5
  done
  kill -KILL "$CLAUDE_PID" 2>/dev/null || true
}

cleanup() {
  trap - EXIT
  trap '' INT TERM HUP
  [[ "$STATUS" != running ]] || save_meta interrupted "The runner stopped before Claude finished" || true
  [[ -z "$CLAUDE_PID" ]] || stop_claude
}

prepare_checkout() {
  local default lock
  exec {lock}> "$SESSIONS_DIR/${REPO/\//--}.clone.lock"
  flock "$lock"
  [[ -e "$BASE_DIR" ]] || gh repo clone "$REPO" "$BASE_DIR" >&2 {lock}>&- || die "Cannot clone $REPO"
  exec {lock}>&-
  is_clone_of "$BASE_DIR" "$REPO" ||
    finish 1 ERROR error "$BASE_DIR is not a clone of $REPO" "$BASE_DIR is not a clone of $REPO"
  git_retry -C "$BASE_DIR" fetch --quiet origin --prune ||
    { printf 'Warning: cannot fetch %s: %s\n' "$REPO" "$GIT_ERROR" >&2; return 0; }
  default="$(git -C "$BASE_DIR" symbolic-ref --quiet --short refs/remotes/origin/HEAD)" || return 0
  [[ "$(git -C "$BASE_DIR" branch --show-current)" == "${default#origin/}" ]] || return 0
  [[ -z "$(git -C "$BASE_DIR" status --porcelain)" ]] || return 0
  git -C "$BASE_DIR" merge --quiet --ff-only "$default" >&2 ||
    printf 'Warning: cannot fast-forward %s\n' "$BASE_DIR" >&2
}

# Usage: build_prompt fresh|resume
build_prompt() {
  if [[ "$1" == resume ]]; then
    printf 'Continue the /my-pickup-ticket run for %s.\n' "$ISSUE_URL"
    [[ -z "$ANSWERS" ]] ||
      printf '\nThese answer your open questions: %s. Finish the plan, then continue the route.\n' "${ANSWERS%.}"
  else
    printf '/my-pickup-ticket %s\n' "$ISSUE_URL"
    if [[ -n "$ANSWERS" ]]; then
      printf '\nAn earlier session asked these questions:\n\n%s\n' "${QUESTIONS:-(not saved)}"
      printf '\nThe user answered: %s\n' "$ANSWERS"
    fi
  fi
  [[ -z "$INSTRUCTIONS" ]] || printf '\nDriver instructions:\n%s\n' "$INSTRUCTIONS"
  cat <<PROMPT

Unattended run: no user can answer questions.

Standing constraints:
- When you have an important open question, do not guess. This applies to triage, research, planning, and each later step. Stop before you build, and ask. The driver sends your questions to the user and resumes this session with the answers.
- To ask, end your final message with the section below. Put it last. Make it complete without the rest of the message. Leave it out when you have no question.

OPEN_QUESTIONS:
1. <question>
   Context: <the facts that the user needs to decide>
   Options: A) <option and trade-off> B) <option and trade-off>
   Recommended: <option and one-line reason>

- Make small decisions yourself. Record them as assumptions in the pull request, and continue.
- Never merge the pull request.
- When the pull request is open, post its link as a comment on issue #$ISSUE once, and once on each other issue that it closes. Do not post it again if a comment already has it.
- In your final message, report any friction with the skills.
PROMPT
}

# Usage: run_claude fresh|resume
run_claude() {
  local dir="$BASE_DIR" flags=(--output-format json --dangerously-skip-permissions --model "$MODEL" --effort "$EFFORT")
  # A time limit stopped long subagents (0 removes it), and a CLI setting beats the user's settings file.
  flags+=(--settings '{"env":{"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS":"'"${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-0}"'"}}')
  if [[ "$1" == resume ]]; then
    [[ -z "$WORKTREE" || ! -d "$WORKTREE" ]] || dir="$WORKTREE"
    flags+=(--resume "$SESSION_ID")
  else
    flags+=(--session-id "$SESSION_ID" -n "${REPO#*/}-issue-$ISSUE")
  fi
  build_prompt "$1" > "$RUN_STEM-prompt.txt"
  # Close the lock here, or a daemon that Claude starts can keep it.
  (cd "$dir" && exec "$CLAUDE_BIN" -p "${flags[@]}") \
    < "$RUN_STEM-prompt.txt" > "$RUN_STEM-run.json" 2> "$RUN_STEM-run.err" 9>&- &
  CLAUDE_PID=$!
  CLAUDE_EXIT=0
  wait "$CLAUDE_PID" || CLAUDE_EXIT=$?
  CLAUDE_PID=""
}

# Print the verdict that the JSON output and the exit code give.
classify() {
  jq -rs --argjson exit "$CLAUDE_EXIT" --arg marker "$MARKER" '
    if length != 1 or (.[0] | type != "object" or .type != "result") then "ERROR"
    else .[0]
      | if .api_error_status == 429 then "RATE_LIMIT"
        elif .stop_reason == "refusal" then "REFUSAL"
        elif .is_error or $exit != 0 then "ERROR"
        elif (.result // "" | test($marker)) then "NEEDS_INPUT"
        else "FINISHED" end
    end' "$RUN_STEM-run.json" 2>/dev/null || echo ERROR
}

result_text() { jq -r '.result // empty' "$RUN_STEM-run.json" 2>/dev/null || true; }

questions_text() {
  jq -r --arg marker "$MARKER" '.result | .[match($marker).offset:] | sub("^\\s+"; "")' "$RUN_STEM-run.json"
}

# Print OPEN, or MERGED for a merge during this run, from a pull request as JSON.
pr_state() {
  jq -r --arg since "$STARTED" 'if .state == "OPEN" then .state
    elif .state == "MERGED" and .mergedAt >= $since then .state else empty end'
}

# GitHub does not link a stacked or partial pull request to its issue, so look for
# the worktree's branch first. Return 1 when there is none and 2 when GitHub cannot tell.
run_pr() {
  local dir branch="" urls url pr state merged="" found=() found_merged=()
  dir="$(find_worktree)"
  dir="${dir:-$WORKTREE}"
  [[ ! -d "$dir" ]] || branch="$(git -C "$dir" branch --show-current)" || branch=""
  if [[ -n "$branch" ]]; then
    pr="$(gh pr list -R "$REPO" --head "$branch" --state all --json url,isCrossRepository,state,mergedAt)" || return 2
    url="$(jq -r --arg since "$STARTED" 'map(select(.isCrossRepository | not))
      | (map(select(.state == "OPEN")) + map(select(.state == "MERGED" and .mergedAt >= $since)))[0].url
      // empty' <<< "$pr")" || return 2
    [[ -z "$url" ]] || { printf '%s\n' "$url"; return 0; }
  fi
  # The issue query has no state, so ask for each one.
  urls="$(gh issue view "$ISSUE" -R "$REPO" --json closedByPullRequestsReferences \
    --jq '.closedByPullRequestsReferences[].url')" || return 2
  for url in $urls; do
    pr="$(gh pr view "$url" --json state,mergedAt)" || return 2
    state="$(pr_state <<< "$pr")" || return 2
    [[ "$state" != OPEN ]] || { printf '%s\n' "$url"; return 0; }
    [[ "$state" != MERGED ]] || merged="$url"
  done
  [[ -z "$merged" ]] || { printf '%s\n' "$merged"; return 0; }
  # Claude can also name a parent or a related pull request, so the body must claim this issue.
  for url in $(result_text | grep -oE "https://github\.com/$REPO/pull/[0-9]+" | sort -u); do
    pr="$(gh pr view "$url" --json state,mergedAt,body)" || return 2
    jq -e --arg claim "\\b(close[sd]?|fix(es|ed)?|resolve[sd]?|part of):?\\s+(($REPO)?#|https://github\\.com/$REPO/issues/)$ISSUE\\b" \
      '.body // "" | test($claim; "i")' <<< "$pr" >/dev/null || continue
    state="$(pr_state <<< "$pr")" || return 2
    [[ "$state" != OPEN ]] || found+=("$url")
    [[ "$state" != MERGED ]] || found_merged+=("$url")
  done
  (( ${#found[@]} )) || found=("${found_merged[@]}")
  (( ${#found[@]} == 1 )) || return 1
  printf '%s\n' "${found[0]}"
}

# Usage: finish <exit code> <STATUS word> <meta status> <note> <text> [extra JSON] [KEY=value]
finish() {
  save_meta "$3" "$4" "${6:-}"
  printf 'STATUS=%s REPO=%s ISSUE=#%s SESSION_ID=%s META=%s%s\n' \
    "$2" "$REPO" "$ISSUE" "$SESSION_ID" "$META_FILE" "${7:+ $7}"
  printf '%s\n' "$5"
  exit "$1"
}

trap cleanup EXIT
trap 'exit 1' INT TERM HUP

# A fresh run must not keep the pull request of an earlier one, which post-merge.sh would match.
MODE=resume extra=""
[[ -n "$RESUME_META" ]] || { MODE=fresh; extra='{"pr_url":null}'; SESSION_ID="$(new_session_id)"; }
STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
save_meta running "Running /my-pickup-ticket" "$extra"
prepare_checkout 9>&-
run_claude "$MODE"
VERDICT="$(classify)"

if [[ "$VERDICT" == REFUSAL && "$MODEL" == *opus* ]]; then
  MODEL=fable
  SESSION_ID="$(new_session_id)"
  RUN_STEM="$RUN_STEM-retry"
  save_meta running "Opus refused. Retrying on fable"
  run_claude fresh
  VERDICT="$(classify)"
fi

TEXT="$(result_text)"
case "$VERDICT" in
  RATE_LIMIT) finish 42 RATE_LIMIT paused_usage_limit "$TEXT" "$TEXT" ;;
  REFUSAL) finish 1 ERROR error "$MODEL refused the request" "$TEXT" ;;
  NEEDS_INPUT)
    questions_text > "$QUESTIONS_FILE"
    finish 20 NEEDS_INPUT needs_input "Claude has open questions" "$(cat "$QUESTIONS_FILE")" \
      "$(jq -n --arg questions_file "$QUESTIONS_FILE" '{$questions_file}')" "QUESTIONS_FILE=$QUESTIONS_FILE" ;;
  FINISHED)
    PR_CHECK=0
    PR_URL="$(run_pr)" || PR_CHECK=$?
    if (( PR_CHECK )) && jq -e --arg marker "$NO_PR_MARKER" '.result // "" | test($marker)' \
      "$RUN_STEM-run.json" >/dev/null; then
      finish 0 COMPLETED completed "No pull request needed" "$TEXT" '{"pr_url":null}'
    fi
    case "$PR_CHECK" in
      0) finish 0 COMPLETED completed "PR: $PR_URL" "$TEXT" "$(jq -n --arg pr_url "$PR_URL" '{$pr_url}')" "PR_URL=$PR_URL" ;;
      1) finish 20 STOPPED stopped "No open pull request is linked to the issue" "$TEXT" '{"pr_url":null}' ;;
      *) finish 20 STOPPED stopped "Cannot check the linked pull requests with gh" "$TEXT" ;;
    esac ;;
  *)
    ERROR_TEXT="${TEXT:-$(tail -c 2000 "$RUN_STEM-run.json")}"$'\n'"$(tail -c 2000 "$RUN_STEM-run.err")"
    finish 1 ERROR error "claude exit code $CLAUDE_EXIT: ${ERROR_TEXT:0:300}" "$ERROR_TEXT" ;;
esac
