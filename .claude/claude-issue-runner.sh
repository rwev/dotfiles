#!/usr/bin/env bash
# Run Claude headless on GitHub issues or on a task. See usage below.
# macOS runs this with Bash 3.2: use no Bash 4 feature, and guard each array that can be empty.
set -euo pipefail

CLAUDE_BIN="${CLAUDE_BIN:-$HOME/.local/bin/claude}"
WORKSPACE_DIR="${CLAUDE_WORKSPACE_DIR:-/workspace}"
SESSIONS_DIR="${CLAUDE_SESSIONS_DIR:-/workspace/claude-sessions}"
export CLAUDE_CODE_SUBAGENT_MODEL="${CLAUDE_CODE_SUBAGENT_MODEL:-sonnet}"

usage() {
  cat <<'USAGE'
Usage:
  claude-issue-runner.sh --repo owner/name [--issue N]... [--task TEXT] [options]
  claude-issue-runner.sh --resume <meta.json> [--task TEXT] [options]

A fresh run needs --issue, --task, or both.
  With issues, Claude runs /my-pickup-ticket on them, as one batch. The task
  text is added to that prompt.
  With a task only, the task is the prompt. It can start with /skill-name.
A resume continues the same session. Its --task carries the answers to the
questions, or any follow-up.

Options:
  --model NAME    Default: opus. A resume keeps the saved model.
  --effort LEVEL  Default: high. A resume keeps the saved effort.

Output:
  One JSON object on stdout, the same as the saved metadata. "meta" is its path,
  and "note" says how the run ended. Claude gives "summary", "pr_url", and
  "questions". Send the questions to the user as they are.

Exit codes:
  0   completed. A pull request, if "pr_url" names one, is open or was merged
      during the run.
  20  needs_input, or stopped before the work was done.
  42  paused_usage_limit. "note" holds the reset time. Resume after it.
  1   error, or the run was interrupted.

Environment:
  CLAUDE_SESSIONS_DIR         Metadata and logs (default: /workspace/claude-sessions).
  CLAUDE_WORKSPACE_DIR        Parent of the checkouts (default: /workspace).
  CLAUDE_BIN                  Claude CLI (default: ~/.local/bin/claude).
  CLAUDE_CODE_SUBAGENT_MODEL  Subagent model (default: sonnet).
USAGE
}

SCHEMA='{"type":"object","required":["outcome","summary","pr_url"],"properties":{
  "outcome":{"enum":["completed","needs_input","stopped"],
    "description":"completed: the work is done, and its pull request is open if it changed a repo. needs_input: a decision needs the user. stopped: you cannot finish."},
  "summary":{"type":"string","description":"What you did, the check results, and the follow-ups."},
  "pr_url":{"type":["string","null"],"description":"The pull request of this work, or null when there is none."},
  "questions":{"type":"array","items":{"type":"string"},
    "description":"One entry per open question, with its context, options, and your recommendation. Each must be clear without the rest of the answer."}}}'

read -r -d '' RULES <<'RULES_TEXT' || true
This run is unattended: no user can answer. Follow the "Unattended run" rules in ~/.agents/references/orchestration.md.
- Do not guess on an important decision. Stop before you build, and ask.
- Never merge a pull request.
- When the pull request is open, post its link as a comment once on each issue that it closes. Skip an issue that already has the link.
RULES_TEXT

die() { printf '%s\n' "$*" >&2; exit 1; }

REPO="" ISSUES=() TASK="" MODEL="" EFFORT="" RESUME_META=""
SESSION_ID="" STATUS="" CLAUDE_PID="" CLAUDE_EXIT=0 LOCKS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --repo|--issue|--task|--model|--effort|--resume) [[ -n "${2:-}" ]] || die "$1 needs a value" ;;
    *) usage >&2; die "Unknown argument: $1" ;;
  esac
  case "$1" in
    --repo) REPO="$2" ;;
    --issue) ISSUES+=("$2") ;;
    --task) TASK="$2" ;;
    --model) MODEL="$2" ;;
    --effort) EFFORT="$2" ;;
    --resume) RESUME_META="$2" ;;
  esac
  shift 2
done

case "$OSTYPE" in
  linux*) LOCKER=(flock) WAIT_FLAG=-w HELD_CODE=1 ;;
  darwin*) LOCKER=(lockf -s) WAIT_FLAG=-t HELD_CODE=75 ;;
  *) die "claude-issue-runner.sh runs only on Linux and macOS, not on $OSTYPE" ;;
esac
command -v "${LOCKER[0]}" > /dev/null || die "claude-issue-runner.sh needs ${LOCKER[0]}, which is not on PATH"

meta_get() { jq -r "$1 // empty" "$META_FILE"; }

lower() { LC_ALL=C tr '[:upper:]' '[:lower:]' <<< "$1"; }

read_issues() {
  local line
  ISSUES=()
  while IFS= read -r line; do ISSUES+=("$line"); done
}

if [[ -n "$RESUME_META" ]]; then
  [[ -z "$REPO" ]] && (( ! ${#ISSUES[@]} )) || die "--resume reads the repo and the issues from the metadata"
  [[ -e "$RESUME_META" ]] && META_FILE="$(realpath -- "$RESUME_META")" || die "Metadata not found: $RESUME_META"
  jq -e 'type == "object"' "$META_FILE" >/dev/null 2>&1 || die "Metadata is not a JSON object: $META_FILE"
  REPO="$(meta_get .repo)"
  read_issues < <(meta_get '.issues[]?')
else
  [[ -n "$REPO" ]] && { (( ${#ISSUES[@]} )) || [[ -n "$TASK" ]]; } ||
    { usage >&2; die "Give --repo with --issue or --task, or give --resume"; }
fi
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "Invalid repo: $REPO"
for issue in ${ISSUES[@]+"${ISSUES[@]}"}; do
  [[ "$issue" =~ ^[1-9][0-9]*$ ]] || die "Invalid issue number: $issue"
done
# The sorted order keeps two batches from each holding a lock that the other needs.
(( ! ${#ISSUES[@]} )) || read_issues < <(printf '%s\n' "${ISSUES[@]}" | sort -nu)

mkdir -p "$SESSIONS_DIR"
SESSIONS_DIR="$(cd "$SESSIONS_DIR" && pwd)"
BASE_DIR="$WORKSPACE_DIR/${REPO#*/}"
STEM="$SESSIONS_DIR/${REPO/\//--}"
# BSD date has no milliseconds.
STAMP="$(jq -nr 'now | "\(floor | strftime("%Y%m%dT%H%M%S")).\((. * 1000 | floor) % 1000 + 1000 | tostring | .[1:])Z"')"
[[ -n "$RESUME_META" ]] || META_FILE="$STEM-${ISSUES[0]:-task-$STAMP-$$}.json"
RUN_LOG="${META_FILE%.json}-$STAMP-run.json"

take_lock() {
  local fd=$((10 + ${#LOCKS[@]})) code=0
  eval "exec $fd> \"\$1\""
  "${LOCKER[@]}" "$WAIT_FLAG" 2 "$fd" || code=$?
  (( code != HELD_CODE )) || die "Another run holds the lock: $1"
  (( ! code )) || die "Cannot lock $1: ${LOCKER[0]} exited with $code"
  LOCKS+=("$fd")
}

# A child that stays alive, such as a daemon, must not keep a lock.
close_locks() {
  local fd
  for fd in "${LOCKS[@]}"; do eval "exec $fd>&-"; done
}

for issue in ${ISSUES[@]+"${ISSUES[@]}"}; do take_lock "$STEM-$issue.lock"; done
(( ${#ISSUES[@]} )) || take_lock "${META_FILE%.json}.lock"

if [[ -n "$RESUME_META" ]]; then
  SESSION_ID="$(meta_get .session_id)"
  [[ -n "$SESSION_ID" ]] || die "Metadata has no session_id: $META_FILE"
  MODEL="${MODEL:-$(meta_get .model)}"
  EFFORT="${EFFORT:-$(meta_get .effort)}"
elif [[ $OSTYPE == darwin* ]]; then
  SESSION_ID="$(lower "$(uuidgen)")"
else
  SESSION_ID="$(cat /proc/sys/kernel/random/uuid)"
fi
MODEL="${MODEL:-opus}"
EFFORT="${EFFORT:-high}"

# Usage: save_meta <status> <note> [extra JSON object]
save_meta() {
  local tmp
  tmp="$(mktemp "$META_FILE.tmp.XXXXXX")"
  jq -n --arg meta "$META_FILE" --arg repo "$REPO" --arg session_id "$SESSION_ID" \
    --arg status "$1" --arg note "$2" --arg model "$MODEL" --arg effort "$EFFORT" \
    --arg run_log "$RUN_LOG" --argjson extra "${3:-"{}"}" \
    '{$meta, $repo, issues: ($ARGS.positional | map(tonumber)), $session_id, $status, $note, $model, $effort,
      $run_log, updated_at: (now | todate)} + $extra' --args ${ISSUES[@]+"${ISSUES[@]}"} > "$tmp"
  mv "$tmp" "$META_FILE"
  STATUS="$1"
}

# Usage: finish <exit code> <status> <note> [extra JSON object]
finish() {
  save_meta "$2" "$3" "${4:-}"
  cat "$META_FILE"
  exit "$1"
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
  local code=$?
  trap - EXIT
  trap '' INT TERM HUP
  [[ "$STATUS" != running ]] || save_meta interrupted "The runner stopped before Claude finished" || true
  [[ -z "$CLAUDE_PID" ]] || stop_claude
  # Bash 3.2 exits 0 after a fatal expansion error, and 0 means completed.
  (( code )) || [[ "$STATUS" == completed ]] || exit 1
}

is_clone_of() {
  local url name pattern='^(https://([^/@]*@)?github\.com/|git@github\.com:|ssh://git@github\.com/)(.+)$'
  url="$(git -C "$1" config remote.origin.url)" || return 1
  url="$(lower "$url")"
  name="$(lower "$2")"
  url="${url%/}"
  url="${url%.git}"
  [[ "$url" =~ $pattern && "${BASH_REMATCH[3]}" == "$name" ]]
}

prepare_checkout() {
  local default
  # Errexit is off here, because the caller tests the result of this function.
  exec 9> "$STEM.clone.lock" || return 1
  "${LOCKER[@]}" 9 || return 1
  [[ -e "$BASE_DIR" ]] || gh repo clone "$REPO" "$BASE_DIR" >&2 9>&- ||
    { printf 'Cannot clone %s\n' "$REPO" >&2; return 1; }
  exec 9>&-
  is_clone_of "$BASE_DIR" "$REPO" || { printf '%s is not a clone of %s\n' "$BASE_DIR" "$REPO" >&2; return 1; }
  git -C "$BASE_DIR" fetch --quiet origin --prune >&2 ||
    { printf 'Warning: cannot fetch %s\n' "$REPO" >&2; return 0; }
  default="$(git -C "$BASE_DIR" symbolic-ref --quiet --short refs/remotes/origin/HEAD)" || return 0
  [[ "$(git -C "$BASE_DIR" branch --show-current)" == "${default#origin/}" ]] || return 0
  [[ -z "$(git -C "$BASE_DIR" status --porcelain)" ]] || return 0
  git -C "$BASE_DIR" merge --quiet --ff-only "$default" >&2 ||
    printf 'Warning: cannot fast-forward %s\n' "$BASE_DIR" >&2
}

build_prompt() {
  if [[ -n "$RESUME_META" ]]; then
    printf '%s\n' "${TASK:-Continue the run.}"
  elif (( ${#ISSUES[@]} )); then
    printf '/my-pickup-ticket'
    printf " https://github.com/$REPO/issues/%s" "${ISSUES[@]}"
    printf '\n'
    [[ -z "$TASK" ]] || printf '\n%s\n' "$TASK"
  else
    printf '%s\n' "$TASK"
  fi
}

run_claude() {
  local prompt flags=(-p --output-format json --json-schema "$SCHEMA" --append-system-prompt "$RULES"
    --dangerously-skip-permissions --permission-prompts none --model "$MODEL" --effort "$EFFORT")
  # A time limit stopped long subagents (0 removes it), and a CLI setting beats the user's settings file.
  flags+=(--settings '{"env":{"CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS":"'"${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-0}"'"}}')
  if [[ -n "$RESUME_META" ]]; then
    flags+=(--resume "$SESSION_ID")
  else
    flags+=(--session-id "$SESSION_ID" -n "${REPO#*/}-${ISSUES[0]:-task}")
  fi
  prompt="$(build_prompt)"
  (cd "$BASE_DIR" && close_locks && exec "$CLAUDE_BIN" "${flags[@]}") \
    <<< "$prompt" > "$RUN_LOG" 2> "${RUN_LOG%.json}.err" &
  CLAUDE_PID=$!
  wait "$CLAUDE_PID" || CLAUDE_EXIT=$?
  CLAUDE_PID=""
}

# Print how the run ended, from the JSON output and the exit code.
classify() {
  jq -rs --argjson exit "$CLAUDE_EXIT" '
    if length != 1 or (.[0] | type != "object" or .type != "result") then "error"
    else .[0]
      | if .api_error_status == 429 then "limit"
        elif .stop_reason == "refusal" then "refusal"
        elif .is_error or $exit != 0 or (.structured_output | type != "object") then "error"
        elif .structured_output | .outcome == "needs_input" or (.questions | length) > 0 then "needs_input"
        else .structured_output.outcome end
    end' "$RUN_LOG" 2>/dev/null || echo error
}

# Claude reports the pull request, so check that it is one of this repo and of this run.
is_run_pr() {
  local number repo pr
  number="$(lower "$1")"
  repo="$(lower "$REPO")"
  number="${number#"https://github.com/$repo/pull/"}"
  [[ "$number" =~ ^[0-9]+$ ]] || return 1
  pr="$(gh pr view "$1" --json state,mergedAt)" || return 1
  jq -e --arg since "$STARTED" '.state == "OPEN" or (.state == "MERGED" and .mergedAt >= $since)' <<< "$pr" >/dev/null
}

trap cleanup EXIT
trap 'exit 1' INT TERM HUP

STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
save_meta running "Running"
(close_locks && prepare_checkout) || finish 1 error "Cannot prepare the checkout at $BASE_DIR"
run_claude

VERDICT="$(classify)"
TEXT="$(jq -r '.result // empty' "$RUN_LOG" 2>/dev/null)" || TEXT=""
case "$VERDICT" in
  limit) finish 42 paused_usage_limit "$TEXT" ;;
  refusal) finish 1 error "$MODEL refused the request" ;;
  error)
    TEXT="${TEXT:-$(tail -c 2000 "$RUN_LOG")}"$'\n'"$(tail -c 2000 "${RUN_LOG%.json}.err")"
    finish 1 error "claude exit code $CLAUDE_EXIT: ${TEXT:0:2000}" ;;
esac

REPORT="$(jq -c '.structured_output | {summary, pr_url, questions} | del(.[] | nulls)' "$RUN_LOG")"
case "$VERDICT" in
  needs_input) finish 20 needs_input "Claude has open questions" "$REPORT" ;;
  completed)
    PR_URL="$(jq -r '.pr_url // empty' <<< "$REPORT")"
    [[ -n "$PR_URL" ]] || finish 0 completed "No pull request" "$REPORT"
    is_run_pr "$PR_URL" || finish 20 stopped "Cannot confirm an open pull request of $REPO at $PR_URL" "$REPORT"
    finish 0 completed "PR: $PR_URL" "$REPORT" ;;
  *) finish 20 stopped "Claude stopped before the work was done" "$REPORT" ;;
esac
