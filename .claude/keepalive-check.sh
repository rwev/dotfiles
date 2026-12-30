#!/usr/bin/env bash
# Report issue runs that changed status, and whether work still runs. See usage below.
set -euo pipefail

SESSIONS_DIR="${CLAUDE_SESSIONS_DIR:-/workspace/claude-sessions}"
HOLD_SECONDS="${KEEPALIVE_HOLD_SECONDS:-720}"
POLL_SECONDS="${KEEPALIVE_POLL_SECONDS:-15}"
LEDGER="$SESSIONS_DIR/keepalive-notified.tsv"

usage() {
  cat <<'USAGE'
Usage:
  keepalive-check.sh [--hold] [--dry-run]

Prints one line for each issue run that stopped running since the last report,
and NOTHING_RUNNING when no runner, queue, waiter, or merge watcher is alive.

Options:
  --hold      Report, wait until no work runs or the time is over, and report again.
  --dry-run   Do not write the ledger. Print its new rows on stderr.

Exit codes:
  0   Nothing to report, and work still runs.
  10  A report line was printed.
  1   Usage or script error.

Environment:
  CLAUDE_SESSIONS_DIR     Metadata and ledger (default: /workspace/claude-sessions).
  KEEPALIVE_HOLD_SECONDS  Longest wait of --hold (default: 720).
  KEEPALIVE_POLL_SECONDS  Time between checks during --hold (default: 15).
USAGE
}

die() { printf '%s\n' "$*" >&2; exit 1; }

HOLD="" DRY_RUN="" DRY_ROWS="" REPORTED=0 RUNNERS_ALIVE=0 WAITERS_ALIVE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --hold) HOLD=1 ;;
    --dry-run) DRY_RUN=1 ;;
    *) usage >&2; die "Unknown argument: $1" ;;
  esac
  shift
done
[[ "$HOLD_SECONDS" =~ ^[0-9]+$ ]] || die "Invalid KEEPALIVE_HOLD_SECONDS: $HOLD_SECONDS"
[[ "$POLL_SECONDS" =~ ^[1-9][0-9]*$ ]] || die "Invalid KEEPALIVE_POLL_SECONDS: $POLL_SECONDS"
[[ -d "$SESSIONS_DIR" ]] || die "Sessions folder not found: $SESSIONS_DIR"

# The patterns are anchored so that a shell that only mentions a script does not count,
# and they accept no -c (a command string) or -n (a syntax check).
env_prefix='(([^ ]*/)?env ([A-Za-z_][A-Za-z0-9_]*=[^ ]* )*)?'
option='(-[abefhiklmprtuvxBCEHPT]+ |-[abefhiklmprtuvxBCEHPT]*[oO] [a-z_]+ |--(norc|noprofile|posix|login) )'
interpreter="(${env_prefix}([^ ]*/)?(ba)?sh ${option}*)?"
RUNNERS="^${interpreter}([^ ]*/)?claude-issue-runner\.sh( |$)"
WAITERS="^${interpreter}(/workspace/claude-sessions/(resume|queue|start)-[^ ]*\.sh|([^ ]*/)?merge-when-green\.sh)( |$)"
RELATIVE_WAITERS="^${interpreter}(\./)?(resume|queue|start)-[^ /]*\.sh( |$)"

# pgrep exits 1 when nothing matches.
find_processes() {
  local status=0
  pgrep "$@" || status=$?
  (( status <= 1 )) || die "pgrep failed with exit code $status"
}

count_processes() {
  local pids pid
  RUNNERS_ALIVE="$(find_processes -fc -- "$RUNNERS")"
  WAITERS_ALIVE="$(find_processes -fc -- "$WAITERS")"
  pids="$(find_processes -f -- "$RELATIVE_WAITERS")"
  for pid in $pids; do
    [[ ! "/proc/$pid/cwd" -ef "$SESSIONS_DIR" ]] || WAITERS_ALIVE=$((WAITERS_ALIVE + 1))
  done
}

ledger_rows() {
  [[ ! -f "$LEDGER" ]] || cat -- "$LEDGER"
  printf '\n%s' "$DRY_ROWS"
}

# Usage: record <meta name> <status> <pr_url>
record() {
  local row
  row="$1"$'\t'"$2"$'\t'"$3"
  if [[ -n "$DRY_RUN" ]]; then
    DRY_ROWS+="$row"$'\n'
    printf '(dry-run) ledger: %s\n' "$row" >&2
  else
    printf '%s\n' "$row" >&8
  fi
}

report() {
  local -A last_status=() last_url=()
  local file name fields status repo issue note url line
  count_processes
  if [[ -z "$DRY_RUN" ]]; then
    exec 8>>"$LEDGER"
    flock 8
    [[ -z "$(tail -c 1 -- "$LEDGER")" ]] || printf '\n' >&8
  fi
  while IFS=$'\t' read -r name status url; do
    [[ -n "$name" ]] || continue
    last_status["$name"]="$status"
    last_url["$name"]="$url"
  done < <(ledger_rows)

  for file in "$SESSIONS_DIR"/*.json; do
    name="${file##*/}"
    [[ "$name" =~ ^.+--.+-[0-9]+\.json$ ]] || continue
    # A tab separator would merge empty fields, so use the unit separator.
    fields="$(jq -r 'select(.status | type == "string" and . != "")
      | [.status, .repo, .issue // .issue_number, .note, .pr_url]
      | map(. // "" | tostring | gsub("[\t\r\n\u001f]+"; " ")) | join("\u001f")' "$file" 2>/dev/null)" || fields=""
    if [[ -z "$fields" ]]; then
      printf 'Warning: skipped a metadata file with invalid JSON or no status: %s\n' "$file" >&2
      continue
    fi
    IFS=$'\037' read -r status repo issue note url <<< "$fields"
    if [[ "$status" == running ]]; then
      [[ "${last_status[$name]-}" == running ]] || record "$name" "$status" "$url"
    elif [[ "${last_status[$name]-}" != "$status" || "${last_url[$name]-}" != "$url" ]]; then
      line="$repo#$issue $status: ${note:0:200}"
      [[ -z "$url" ]] || line+=" $url"
      printf '%s\n' "$line"
      REPORTED=1
      record "$name" "$status" "$url"
    fi
  done
  [[ -n "$DRY_RUN" ]] || exec 8>&-

  # Counted before the metadata is read, so a run that just ended has its final status above.
  if (( RUNNERS_ALIVE == 0 && WAITERS_ALIVE == 0 )); then
    printf 'NOTHING_RUNNING\n'
    REPORTED=1
  fi
}

report
if [[ -n "$HOLD" ]]; then
  deadline=$((SECONDS + HOLD_SECONDS))
  while (( (RUNNERS_ALIVE || WAITERS_ALIVE) && SECONDS < deadline )); do
    left=$((deadline - SECONDS))
    sleep $((left < POLL_SECONDS ? left : POLL_SECONDS))
    count_processes
  done
  report
fi
exit $((REPORTED ? 10 : 0))
