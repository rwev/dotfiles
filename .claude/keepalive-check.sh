#!/usr/bin/env bash
# Report issue runs that changed status, and whether work still runs. See usage below.
set -euo pipefail

SESSIONS_DIR="${CLAUDE_SESSIONS_DIR:-/workspace/claude-sessions}"
HOLD_SECONDS="${KEEPALIVE_HOLD_SECONDS:-720}"
POLL_SECONDS="${KEEPALIVE_POLL_SECONDS:-15}"
PROC_DIR="${KEEPALIVE_PROC_DIR:-/proc}" # Only the tests set it.
LEDGER="$SESSIONS_DIR/keepalive-notified.tsv"

usage() {
  cat <<'USAGE'
Usage:
  keepalive-check.sh [--hold] [--remind] [--dry-run]

Reports issue runs that stopped running since the last report, and reports
when no work runs. Run it outside the Claude sandbox. The sandbox hides the
processes of the host.

These processes count as work:
  - Claude Code. Its daemon and helper processes do not count.
  - A Gradle client. The Gradle and Kotlin daemons do not count.
  - claude-issue-runner.sh and merge-when-green.sh.
  - A *.sh script in the sessions folder, but not keepalive-check.sh.

A run that post-merge.sh marked as merged is recorded, but not reported.

Output lines:
  OWNER/REPO#N STATUS: NOTE [PR URL]
                    A run has a new status, URL, or update time.
  OWNER/REPO#N lost: ...
                    The runner of the run ended, but the status is still running.
  NOTHING_RUNNING   No work runs. It prints again only after work ran, with
                    another line, or with --remind.
  WORK_RUNNING      Last line of --hold: work still runs, but this script no
                    longer waits for it.

Options:
  --hold      Report, and wait while work runs until there is a line or the time
              is over. After the first line, report one more time.
  --remind    Print NOTHING_RUNNING again when it was reported before.
  --dry-run   Do not write the ledger. Print its new rows on stderr.

Exit codes:
  0   Nothing new. Work can run or not.
  10  A line was printed.
  1   Usage or script error.

Ledger (keepalive-notified.tsv), tab-separated columns:
  name, status, url, updated_at of the metadata, reported_at (UTC).
  The name "box" has the status "idle" or "active".

Environment:
  CLAUDE_SESSIONS_DIR     Metadata and ledger (default: /workspace/claude-sessions).
  KEEPALIVE_HOLD_SECONDS  Longest wait of --hold (default: 720).
  KEEPALIVE_POLL_SECONDS  Time between checks during --hold (default: 15).
USAGE
}

die() { printf '%s\n' "$*" >&2; exit 1; }

HOLD="" REMIND="" DRY_RUN="" DRY_ROWS="" REPORTED=0 IDLE_PRINTED="" ALIVE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --hold) HOLD=1 ;;
    --remind) REMIND=1 ;;
    --dry-run) DRY_RUN=1 ;;
    *) usage >&2; die "Unknown argument: $1" ;;
  esac
  shift
done

missing=""
[[ $OSTYPE == linux* ]] || missing+=", Linux"
(( BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] >= 404 )) || missing+=", Bash 4.4 or newer"
command -v flock > /dev/null || missing+=", flock"
[[ -z "$missing" ]] || die "keepalive-check.sh runs only on Linux. Missing: ${missing#, }"

declare -A WARNED=()
[[ "$HOLD_SECONDS" =~ ^(0|[1-9][0-9]*)$ ]] || die "Invalid KEEPALIVE_HOLD_SECONDS: $HOLD_SECONDS"
[[ "$POLL_SECONDS" =~ ^[1-9][0-9]*$ ]] || die "Invalid KEEPALIVE_POLL_SECONDS: $POLL_SECONDS"
[[ -d "$SESSIONS_DIR" ]] || die "Sessions folder not found: $SESSIONS_DIR"

# Usage: is_claude <argv...>
is_claude() {
  local arg
  if [[ "${1##*/}" == node ]]; then
    shift
    while [[ "${1-}" == -* ]]; do shift; done
    # An npm bin link is the script itself, so only the first non-option argument counts.
    if [[ "${1-}" != */claude ]]; then
      while (( $# )) && [[ ! "$1" =~ /@anthropic-ai/claude-(code|agent-sdk)/cli\.(js|mjs)$ ]]; do shift; done
    fi
    (( $# )) || return 1
  elif [[ "${1##*/}" != claude && "$1" != */claude/versions/* ]]; then
    return 1
  fi
  # These helpers stay alive without agent work, but a spare can become a session.
  case "${2-}" in
    daemon|mcp|gateway|remote-control|agents|attach|logs|bg-pty-host) return 1 ;;
  esac
  for arg in "$@"; do
    [[ "$arg" != --bg-pty-host ]] || return 1
  done
}

# Usage: is_gradle_client <argv...>
is_gradle_client() {
  local arg
  [[ "${1##*/}" == java ]] || return 1
  for arg in "$@"; do
    [[ "$arg" != -Dorg.gradle.appname=* ]] || return 0
  done
  return 1
}

# Usage: is_work_script <process folder> <argv...>
is_work_script() {
  local process="$1" script
  shift
  if [[ "${1##*/}" == env ]]; then
    shift
    while [[ "${1-}" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; do shift; done
  fi
  if [[ "${1-}" =~ (^|/)(sh|bash|dash|zsh|ksh)$ ]]; then
    shift
    # No -c (a command string), -n (a syntax check), or -s (commands from stdin).
    while [[ "${1-}" == [-+]* ]]; do
      if [[ "$1" == -- ]]; then
        shift
        break
      elif [[ "$1" =~ ^([-+][abefhiklmprtuvxBCEHPT]+|--(norc|noprofile|posix|login))$ ]]; then
        shift
      elif [[ "$1" =~ ^[-+][abefhiklmprtuvxBCEHPT]*[oO]$ ]] && (( $# > 1 )); then
        shift 2
      else
        return 1
      fi
    done
  fi
  script="${1-}"
  case "${script##*/}" in
    claude-issue-runner.sh|merge-when-green.sh) return 0 ;;
    keepalive-check.sh) return 1 ;;
    *.sh) ;;
    *) return 1 ;;
  esac
  [[ "$script" == */* ]] || script="./$script"
  [[ "$script" == /* ]] || script="$process/cwd/$script"
  [[ "${script%/*}/" -ef "$SESSIONS_DIR" ]]
}

find_work() {
  local file args
  [[ -d "$PROC_DIR" ]] || die "Process folder not found: $PROC_DIR"
  ALIVE=0
  for file in "$PROC_DIR"/[0-9]*/cmdline; do
    # A process can end or be unreadable at any time.
    mapfile -d '' -t args 2>/dev/null < "$file" || continue
    # A rewritten process title can leave empty elements after it.
    while (( ${#args[@]} > 1 )) && [[ -z "${args[-1]}" ]]; do unset 'args[-1]'; done
    (( ${#args[@]} )) || continue
    if (( ${#args[@]} == 1 )) && [[ "${args[0]}" == *" "* ]]; then
      IFS=' ' read -r -d '' -a args < <(printf '%s' "${args[0]}") || true
      (( ${#args[@]} )) || continue
    fi
    if is_claude "${args[@]}" || is_gradle_client "${args[@]}" \
      || is_work_script "${file%/cmdline}" "${args[@]}"; then
      ALIVE=1
      return 0
    fi
  done
}

ledger_rows() {
  [[ ! -f "$LEDGER" ]] || cat -- "$LEDGER"
  printf '\n%s' "$DRY_ROWS"
}

# Usage: record <name> <status> <pr_url> <updated_at>
record() {
  local row
  row="$1"$'\t'"$2"$'\t'"$3"$'\t'"$4"$'\t'"$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [[ -n "$DRY_RUN" ]]; then
    DRY_ROWS+="$row"$'\n'
    printf '(dry-run) ledger: %s\n' "$row" >&2
  else
    printf '%s\n' "$row" >&8
  fi
}

# Prints nothing when the file is invalid or has no status.
meta_fields() {
  # A tab separator would merge empty fields, so use the unit separator.
  local fields
  # jq can print a first object and then fail on the text after it.
  fields="$(jq -r 'select(.status | type == "string" and . != "")
    | [.status, .repo, .issue // .issue_number, .note, .pr_url, .updated_at, .post_merge]
    | map(. // "" | tostring | gsub("[\t\r\n\u001f]+"; " ")) | join("\u001f")' "$1" 2>/dev/null)" || return 0
  printf '%s' "$fields"
}

report() {
  local -A last_status=() last_url=() last_updated=()
  local file name fields status repo issue note url updated post_merge lock line text
  # Scanned before the metadata is read, so a run that just ended has its final status below.
  find_work
  if [[ -z "$DRY_RUN" ]]; then
    exec 8>>"$LEDGER"
    flock 8
    [[ -z "$(tail -c 1 -- "$LEDGER")" ]] || printf '\n' >&8
  fi
  while IFS=$'\037' read -r name status url updated _; do
    [[ -n "$name" ]] || continue
    last_status["$name"]="$status"
    last_url["$name"]="$url"
    last_updated["$name"]="$updated"
  done < <(ledger_rows | tr '\t' '\037')

  while read -r _ name; do
    [[ "$name" =~ ^.+--.+-[0-9]+\.json$ ]] || continue
    file="$SESSIONS_DIR/$name"
    fields="$(meta_fields "$file")"
    lock="${file%.json}.lock"
    # post-merge.sh writes a mark into a lock file that no runner made.
    if [[ "$fields" == running$'\037'* && -f "$lock" && ! -s "$lock" ]] && flock -n -s "$lock" true; then
      # The runner writes its final status before it frees the lock, so read again.
      fields="$(meta_fields "$file")"
      [[ "$fields" != running$'\037'* ]] || fields="lost${fields#running}"
    fi
    if [[ -z "$fields" ]]; then
      [[ -n "${WARNED[$name]-}" ]] \
        || printf 'Warning: skipped a metadata file with invalid JSON or no status: %s\n' "$file" >&2
      WARNED["$name"]=1
      continue
    fi
    IFS=$'\037' read -r status repo issue note url updated post_merge <<< "$fields"
    if [[ "$status" == running ]]; then
      # A lost run reads as running while something else holds its lock for a moment.
      [[ "${last_status[$name]-}" == running ||
        ( "${last_status[$name]-}" == lost && -n "$updated" && "${last_updated[$name]-}" == "$updated" ) ]] ||
        record "$name" "$status" "$url" "$updated"
      continue
    fi
    if [[ "${last_status[$name]-}" == "$status" && "${last_url[$name]-}" == "$url" &&
      ( -z "$updated" || -z "${last_updated[$name]-}" || "${last_updated[$name]-}" == "$updated" ) ]]; then
      # An old row has no update time, so add it to see the next change.
      [[ -z "$updated" || -n "${last_updated[$name]-}" ]] || record "$name" "$status" "$url" "$updated"
      continue
    fi
    # The caller of post-merge.sh has this result already.
    if [[ "$status" == merged && "$post_merge" == true ]]; then
      record "$name" "$status" "$url" "$updated"
      continue
    fi
    [[ "$status" != lost ]] || note="its runner ended and left the status running"
    line="$repo#$issue $status: ${note:0:200}"
    # The added space lets a URL at the end match, and /pull/2 does not match in /pull/25.
    text="$note "
    [[ -z "$url" || "${text:0:201}" =~ "$url"[^[:alnum:]_/?#=\&%-] ]] || line+=" $url"
    printf '%s\n' "$line"
    REPORTED=1
    record "$name" "$status" "$url" "$updated"
  done < <(find -H "$SESSIONS_DIR" -maxdepth 1 -name '*--*.json' -printf '%T@ %f\n' | LC_ALL=C sort -n)

  if (( ALIVE )); then
    [[ "${last_status[box]-}" != idle ]] || record box active "" ""
  elif [[ -z "$IDLE_PRINTED" ]] &&
    { [[ "${last_status[box]-}" != idle || -n "$REMIND" ]] || (( REPORTED )); }; then
    printf 'NOTHING_RUNNING\n'
    REPORTED=1
    IDLE_PRINTED=1
    [[ "${last_status[box]-}" == idle ]] || record box idle "" ""
  fi
  [[ -n "$DRY_RUN" ]] || exec 8>&-
}

wait_and_report() {
  local left=$((deadline - SECONDS))
  sleep $((left < 0 ? 0 : left < POLL_SECONDS ? left : POLL_SECONDS))
  report
}

report
if [[ -n "$HOLD" ]]; then
  deadline=$((SECONDS + HOLD_SECONDS))
  while (( ALIVE && !REPORTED && SECONDS < deadline )); do
    wait_and_report
  done
  if (( REPORTED )); then
    # Changes that belong together then share one wake of the driver.
    wait_and_report
    (( !ALIVE )) || printf 'WORK_RUNNING\n'
  fi
fi
exit $((REPORTED ? 10 : 0))
