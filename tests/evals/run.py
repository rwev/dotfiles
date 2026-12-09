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


def command(harness, prompt_file, extra):
    prompt = prompt_file.read_text()
    if harness == 'claude':
        return ['claude', '-p', prompt, '--output-format', 'stream-json', '--verbose',
                '--permission-mode', 'bypassPermissions', *extra]
    return ['grok', '--prompt-file', str(prompt_file), '--output-format', 'streaming-json',
            '--always-approve', *extra]


def workdir(kind, root):
    dest = root / 'work'
    if kind == 'repo':
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', str(REPO), str(dest)], check=True)
    else:
        shutil.copytree(HERE / 'fixtures' / kind, dest)
        for args in (['init', '-q'], ['add', '.'],
                     ['-c', 'user.name=eval', '-c', 'user.email=eval@example.com',
                      'commit', '-q', '-m', 'fixture']):
            subprocess.run(['git', *args], cwd=dest, check=True)
    return dest


def parse(lines, lane_tool):
    lanes, final = 0, {}
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get('type') == 'tool_call' and re.match(lane_tool, event.get('toolName', '')):
            lanes += 1
        for item in (event.get('message') or {}).get('content') or []:
            if isinstance(item, dict) and item.get('type') == 'tool_use' \
                    and re.match(lane_tool, item.get('name', '')):
                lanes += 1
        if event.get('type') in ('result', 'end', 'error'):
            final = event
    return lanes, final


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
        cwd = workdir(task['workdir'], root)
        prompt_file = root / 'prompt.md'
        prompt_file.write_text(task['prompt'])
        start = time.monotonic()
        stdout, exit_code = run_group(command(args.harness, prompt_file, args.extra), cwd,
                                      args.timeout)
        wall = round(time.monotonic() - start, 1)
        if args.raw_dir:
            Path(args.raw_dir).mkdir(parents=True, exist_ok=True)
            (Path(args.raw_dir) / f"{task['id']}.jsonl").write_text(stdout)
        lanes, final = parse(stdout.splitlines(), args.lane_tool)
        check = None
        if task.get('check'):
            check = run_group(task['check'], cwd, args.timeout, shell=True)[1] == 0
        return {
            'id': task['id'], 'skill': task['skill'], 'harness': args.harness,
            'exit': exit_code, 'wall_s': wall, 'turns': final.get('num_turns'),
            'cost_usd': final.get('total_cost_usd'), 'usage': final.get('usage'),
            'lanes': lanes, 'check': check,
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
    for task in tasks:
        if args.dry_run:
            print(task['id'], task['skill'], task['workdir'])
            continue
        row = run_task(task, args)
        with open(args.out, 'a') as out:
            out.write(json.dumps(row) + '\n')
        print(json.dumps(row), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
