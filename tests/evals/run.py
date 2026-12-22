#!/usr/bin/env python3
"""Run the fixed eval tasks headless on one harness and log one JSON line per task."""
import argparse
import json
import os
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LANE_TOOL = r'(?i)^(task|agent|(spawn_)?sub_?agent|spawn_?agent)$'
VERDICT = re.compile(r'(?i)verdict[^a-z]*(?:is[^a-z]+)?(ship as-is|ship with fixes|do not ship|'
                     r'approved|needs fixes|needs context)')
MAX_CITED_LINES = 10


def command(harness, prompt_file, extra):
    prompt = prompt_file.read_text()
    if harness == 'claude':
        return ['claude', '-p', prompt, '--output-format', 'stream-json', '--verbose',
                '--permission-mode', 'bypassPermissions', *extra]
    return ['grok', '--prompt-file', str(prompt_file), '--output-format', 'streaming-json',
            '--always-approve', *extra]


def workdir(kind, root, patch=None):
    dest = root / 'work'
    if kind == 'repo':
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', str(REPO), str(dest)], check=True)
    else:
        shutil.copytree(HERE / 'fixtures' / kind, dest)
        for args in (['init', '-q'], ['add', '.'],
                     ['-c', 'user.name=eval', '-c', 'user.email=eval@example.com',
                      'commit', '-q', '-m', 'fixture']):
            subprocess.run(['git', *args], cwd=dest, check=True)
    if patch:
        subprocess.run(['git', 'apply', str(HERE / 'fixtures' / patch)], cwd=dest, check=True)
    return dest


def block_lines(path, start):
    """Line numbers of the block that begins with start and ends at a blank line."""
    lines = path.read_text().splitlines()
    first = next(i for i, line in enumerate(lines, 1) if line.startswith(start))
    last = first
    while last < len(lines) and lines[last].strip():
        last += 1
    return range(first, last + 1)


def report_finds(report, file, planted, verdicts):
    """True when the report cites the planted lines and its last verdict is in verdicts."""
    found = VERDICT.findall(report)
    if not found or found[-1].lower() not in [verdict.lower() for verdict in verdicts]:
        return False
    cited = re.finditer(rf'{re.escape(file)}[`"\]]*(?::|#L|,? lines? )(\d+)(?:\s*[-\u2013]\s*L?(\d+))?',
                        report)
    for match in cited:
        first, last = int(match[1]), int(match[2] or match[1])
        if last - first < MAX_CITED_LINES and first <= planted[-1] and last >= planted[0]:
            return True
    return False


def parse(lines, lane_tool):
    """Return the lane count, the final event, and the report text."""
    lanes, final, text = 0, {}, []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get('type') == 'tool_call' and re.match(lane_tool, event.get('toolName', '')):
            lanes += 1
        if event.get('type') == 'text':
            text.append(event.get('data') or '')
        for item in (event.get('message') or {}).get('content') or []:
            if isinstance(item, dict) and item.get('type') == 'tool_use' \
                    and re.match(lane_tool, item.get('name', '')):
                lanes += 1
        if event.get('type') in ('result', 'end', 'error'):
            final = event
    return lanes, final, final.get('result') or ''.join(text)


def run_group(cmd, cwd, timeout, **kwargs):
    """Run cmd in its own process group; on timeout kill the whole group."""
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True, **kwargs)
    try:
        stdout, _ = proc.communicate(timeout=timeout)
        return stdout, proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        stdout, _ = proc.communicate()
        return stdout, 'timeout'


def run_task(task, args):
    with tempfile.TemporaryDirectory(prefix=f"eval-{task['id']}-") as tmp:
        root = Path(tmp)
        cwd = workdir(task['workdir'], root, task.get('patch'))
        expect = task.get('expect')
        planted = expect and block_lines(cwd / expect['file'], expect['block'])
        prompt_file = root / 'prompt.md'
        prompt_file.write_text(task['prompt'])
        start = time.monotonic()
        stdout, exit_code = run_group(command(args.harness, prompt_file, args.extra), cwd,
                                      args.timeout)
        wall = round(time.monotonic() - start, 1)
        if args.raw_dir:
            Path(args.raw_dir).mkdir(parents=True, exist_ok=True)
            (Path(args.raw_dir) / f"{task['id']}.jsonl").write_text(stdout)
        lanes, final, report = parse(stdout.splitlines(), args.lane_tool)
        checks = []
        if task.get('check'):
            checks.append(run_group(task['check'], cwd, args.timeout, shell=True)[1] == 0)
        if expect:
            checks.append(report_finds(report, expect['file'], planted, expect['verdicts']))
        if 'max_lanes' in task:
            checks.append(lanes <= task['max_lanes'])
        return {
            'id': task['id'], 'skill': task['skill'], 'harness': args.harness,
            'exit': exit_code, 'wall_s': wall, 'turns': final.get('num_turns'),
            'cost_usd': final.get('total_cost_usd'), 'usage': final.get('usage'),
            'lanes': lanes, 'check': all(checks) if checks else None,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--harness', choices=['claude', 'grok'], required=True)
    parser.add_argument('--only', nargs='*', help='task ids to run')
    parser.add_argument('--out', default='evals.jsonl', help='JSONL file to append to')
    parser.add_argument('--timeout', type=int, default=1800, help='seconds per task and per check')
    parser.add_argument('--raw-dir', help='save each task\'s raw output here')
    parser.add_argument('--lane-tool', default=LANE_TOOL,
                        help='regex for the subagent tool name')
    parser.add_argument('--dry-run', action='store_true', help='print commands only')
    parser.add_argument('extra', nargs='*', help='flags after -- go to the harness')
    args = parser.parse_args()
    tasks = json.loads((HERE / 'tasks.json').read_text())
    if args.only:
        tasks = [task for task in tasks if task['id'] in args.only]
    failed = []
    for task in tasks:
        if args.dry_run:
            print(task['id'], task['skill'], task['workdir'])
            continue
        row = run_task(task, args)
        with open(args.out, 'a') as out:
            out.write(json.dumps(row) + '\n')
        print(json.dumps(row), flush=True)
        if row['check'] is False:
            failed.append(task['id'])
    if failed:
        print('Failed checks: ' + ', '.join(failed), file=sys.stderr)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
