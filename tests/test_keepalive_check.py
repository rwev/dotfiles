"""Run the keepalive check against a fake pgrep and a temporary sessions folder."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / '.claude/keepalive-check.sh'
PR = 'https://github.com/acme/widget/pull/8'
RUNNER_LINE = '100 bash /workspace/scripts/claude-issue-runner.sh --repo acme/widget --issue 7'

# Matches "pid cmdline" lines with the pattern that the script passes, as pgrep -f does.
FAKE_PGREP = r'''#!/bin/bash
[[ ! -f "$FAKE/pgrep-fails" ]] || exit 3
full="" count=""
while [[ "$1" == -?* ]]; do
  case "$1" in
    --) shift; break ;;
    -f) full=1 ;;
    -c) count=1 ;;
    -fc) full=1 count=1 ;;
    *) exit 2 ;;
  esac
  shift
done
[[ -n "$full" && $# == 1 ]] || exit 2
found=0
while read -r pid cmdline; do
  grep -qE -- "$1" <<< "$cmdline" || continue
  found=$((found + 1))
  [[ -n "$count" ]] || echo "$pid"
done < "$FAKE/processes"
[[ -z "$count" ]] || echo "$found"
(( found ))
'''

FAKE_SLEEP = r'''#!/bin/bash
echo "$1" >> "$FAKE/sleeps"
[[ ! -f "$FAKE/during-hold.sh" ]] || source "$FAKE/during-hold.sh"
exec /bin/sleep "$1"
'''


class KeepaliveCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='keepalive-check-')
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.sessions = self.path / 'sessions'
        self.fake = self.path / 'fake'
        for folder in [self.sessions, self.fake, self.path / 'bin']:
            folder.mkdir()
        for name, body in [('pgrep', FAKE_PGREP), ('sleep', FAKE_SLEEP)]:
            (self.path / 'bin' / name).write_text(body)
            (self.path / 'bin' / name).chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'KEEPALIVE'))}
        self.env.update({
            'PATH': f"{self.path / 'bin'}:{os.environ['PATH']}", 'HOME': str(self.path),
            'CLAUDE_SESSIONS_DIR': str(self.sessions), 'FAKE': str(self.fake),
            'KEEPALIVE_HOLD_SECONDS': '20', 'KEEPALIVE_POLL_SECONDS': '1',
        })
        self.ledger = self.sessions / 'keepalive-notified.tsv'
        self.processes(RUNNER_LINE)

    def processes(self, *lines):
        (self.fake / 'processes').write_text(''.join(f'{line}\n' for line in lines))

    def meta(self, issue=7, status='completed', note='Done', pr_url=PR, name=None):
        fields = {'repo': 'acme/widget', 'issue': issue, 'status': status, 'note': note}
        if pr_url is not None:
            fields['pr_url'] = pr_url
        (self.sessions / (name or f'acme--widget-{issue}.json')).write_text(json.dumps(fields))

    def check(self, *args, code=0):
        result = subprocess.run(['bash', str(CHECK), *args], env=self.env, cwd=self.path,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def rows(self):
        return self.ledger.read_text().splitlines()

    def row(self, status, pr_url=PR, issue=7):
        return f'acme--widget-{issue}.json\t{status}\t{pr_url}'

    def snapshot(self):
        return {path.name: path.read_bytes() for path in self.sessions.iterdir()}

    def during_hold(self, script):
        (self.fake / 'during-hold.sh').write_text(script)

    def alive(self, cwd):
        process = subprocess.Popen(['sleep', '60'], cwd=cwd)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process.pid

    def test_a_transition_is_reported_once(self):
        self.meta()
        self.assertEqual(self.check(code=10).stdout, f'acme/widget#7 completed: Done {PR}\n')
        self.assertEqual(self.ledger.read_text(), self.row('completed') + '\n')
        self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('completed')])

    def test_a_new_url_or_status_is_reported(self):
        other = 'https://github.com/acme/widget/pull/9'
        self.ledger.write_text(self.row('completed') + '\n')
        self.meta(pr_url=other)
        self.assertIn(other, self.check(code=10).stdout)
        self.meta(pr_url=other, status='merged')
        self.assertIn('acme/widget#7 merged:', self.check(code=10).stdout)
        self.assertEqual(self.rows(), [self.row('completed'), self.row('completed', other),
                                       self.row('merged', other)])

    def test_a_resumed_run_is_reported_again(self):
        self.meta()
        self.check(code=10)
        self.meta(status='running')
        self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('completed'), self.row('running')])
        self.meta()
        self.assertIn('completed', self.check(code=10).stdout)
        self.assertEqual(self.rows()[-1], self.row('completed'))

    def test_a_running_meta_appends_one_row(self):
        self.ledger.write_text(self.row('running', '') + '\n')
        self.meta(status='running')
        self.meta(issue=9, status='running')
        for _ in range(2):
            self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('running', ''), self.row('running', issue=9)])

    def test_each_report_and_row_is_one_line(self):
        self.meta(status='needs_input', note='two\nlines\tand a tab', pr_url=None)
        self.meta(issue=9, status='error', note='x' * 300, pr_url='')
        out = self.check(code=10).stdout.splitlines()
        self.assertEqual(out, ['acme/widget#7 needs_input: two lines and a tab',
                               f"acme/widget#9 error: {'x' * 200}"])
        self.assertEqual(self.rows(), [self.row('needs_input', ''), self.row('error', '', 9)])

    def test_a_ledger_without_a_final_newline_keeps_its_last_row(self):
        self.ledger.write_text(self.row('running', ''))
        self.meta()
        self.check(code=10)
        self.assertEqual(self.rows(), [self.row('running', ''), self.row('completed')])

    def test_only_primary_metas_are_read(self):
        self.meta(name='acme--widget-7-run.json')
        self.meta(name='acme--widget-7-20261230T025545.504Z-run.json')
        self.meta(name='android-arc-43.json')
        (self.sessions / 'acme--widget-1.json').write_text('{broken')
        (self.sessions / 'acme--widget-2.json').write_text('')
        (self.sessions / 'acme--widget-3.json').write_text('{"repo":"acme/widget","issue":3}')
        self.meta(issue=9)
        result = self.check(code=10)
        self.assertEqual(result.stdout, f'acme/widget#9 completed: Done {PR}\n')
        self.assertEqual(self.rows(), [self.row('completed', issue=9)])
        for number in (1, 2, 3):
            self.assertIn(f'acme--widget-{number}.json', result.stderr)

    def test_a_meta_with_only_issue_number_is_reported(self):
        (self.sessions / 'acme--widget-7.json').write_text(json.dumps(
            {'repo': 'acme/widget', 'issue_number': 7, 'status': 'completed', 'note': 'Done'}))
        self.assertEqual(self.check(code=10).stdout, 'acme/widget#7 completed: Done\n')

    def test_nothing_running(self):
        self.processes()
        self.assertEqual(self.check(code=10).stdout, 'NOTHING_RUNNING\n')
        self.meta()
        self.assertEqual(self.check(code=10).stdout,
                         f'acme/widget#7 completed: Done {PR}\nNOTHING_RUNNING\n')
        self.processes('100 /bin/bash /tmp/merge-when-green.sh 8')
        self.assertEqual(self.check().stdout, '')

    def test_runners_and_waiters_are_found(self):
        for cmdline in [
            '/workspace/scripts/claude-issue-runner.sh --repo a/b --issue 1',
            './claude-issue-runner.sh --resume meta.json',
            '/bin/bash /workspace/scripts/claude-issue-runner.sh --repo a/b',
            'bash claude-issue-runner.sh',
            'sh /x/claude-issue-runner.sh',
            'bash -e /x/claude-issue-runner.sh',
            'bash -eu -o pipefail /x/claude-issue-runner.sh',
            'bash -euo pipefail claude-issue-runner.sh',
            'bash --norc claude-issue-runner.sh',
            '/usr/bin/env bash claude-issue-runner.sh',
            'env FOO=1 bash -e claude-issue-runner.sh',
            '/bin/bash /workspace/claude-sessions/queue-dec30.sh',
            'bash -e /workspace/claude-sessions/resume-0855.sh',
            '/workspace/claude-sessions/start-arc-85.sh',
            '/bin/bash ./merge-when-green.sh 12',
            'bash -euo pipefail /any/where/merge-when-green.sh',
            'merge-when-green.sh 12',
        ]:
            with self.subTest(cmdline=cmdline):
                self.processes(f'999999999 {cmdline}')
                self.assertEqual(self.check('--dry-run').stdout, '')

    def test_mentions_of_a_name_are_not_counted(self):
        for cmdline in [
            "bash -c 'bash /x/claude-issue-runner.sh --repo a/b'",
            '/bin/bash -c claude-issue-runner.sh',
            "bash -ec 'merge-when-green.sh'",
            'bash -n claude-issue-runner.sh',
            'bash -n /workspace/claude-sessions/queue-x.sh',
            'vim queue-x.sh',
            'vim /workspace/claude-sessions/queue-x.sh',
            'grep merge-when-green.sh',
            'timeout 9 bash /x/merge-when-green.sh',
            'bash /workspace/scripts/keepalive-check.sh --hold',
            "bash -c 'keepalive-check.sh # claude-issue-runner.sh merge-when-green.sh'",
            'bash /x/not-claude-issue-runner.sh',
            'bash /x/queue-x.sh',
            'bash /workspace/claude-sessions/slate-44-queue.sh',
        ]:
            with self.subTest(cmdline=cmdline):
                self.processes(f'999999999 {cmdline}')
                self.assertEqual(self.check('--dry-run', code=10).stdout, 'NOTHING_RUNNING\n')

    def test_a_relative_queue_script_counts_only_in_the_sessions_folder(self):
        inside, outside = self.alive(self.sessions), self.alive(self.path)
        for cmdline in ['/bin/bash ./queue-x.sh', 'bash queue-x.sh', 'bash -e resume-x.sh',
                        './start-x.sh']:
            with self.subTest(cmdline=cmdline):
                self.processes(f'{inside} {cmdline}')
                self.assertEqual(self.check().stdout, '')
                self.processes(f'{outside} {cmdline}')
                self.assertEqual(self.check(code=10).stdout, 'NOTHING_RUNNING\n')
        self.processes(f'{outside} bash start-x.sh', f'{inside} bash queue-x.sh')
        self.assertEqual(self.check().stdout, '')
        for cmdline in ['vim queue-x.sh', 'bash -c queue-x.sh', 'bash -n queue-x.sh']:
            with self.subTest(cmdline=cmdline):
                self.processes(f'{inside} {cmdline}')
                self.check(code=10)

    def test_a_dry_run_writes_nothing(self):
        self.meta()
        self.meta(issue=9, status='running')
        for ledger in [None, self.row('running', '')]:
            with self.subTest(ledger=ledger):
                if ledger:
                    self.ledger.write_text(ledger)
                before = self.snapshot()
                result = self.check('--dry-run', code=10)
                self.assertEqual(result.stdout, f'acme/widget#7 completed: Done {PR}\n')
                self.assertIn('(dry-run) ledger: ' + self.row('completed'), result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_hold_reports_what_changed_when_the_work_ends(self):
        self.meta(status='running')
        done = self.path / 'done.json'
        done.write_text(json.dumps({'repo': 'acme/widget', 'issue': 7, 'status': 'completed',
                                    'note': 'Done', 'pr_url': PR}))
        self.during_hold(f': > "$FAKE/processes"; cp "{done}" "{self.sessions}/acme--widget-7.json"')
        start = time.monotonic()
        result = self.check('--hold', code=10)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(result.stdout, f'acme/widget#7 completed: Done {PR}\nNOTHING_RUNNING\n')
        self.assertEqual(self.rows(), [self.row('running'), self.row('completed')])

    def test_hold_waits_for_a_waiter_until_the_time_limit(self):
        self.processes('100 bash /x/merge-when-green.sh')
        self.env['KEEPALIVE_HOLD_SECONDS'] = '2'
        start = time.monotonic()
        self.assertEqual(self.check('--hold').stdout, '')
        self.assertGreaterEqual(time.monotonic() - start, 1)
        self.assertTrue((self.fake / 'sleeps').exists())

    def test_hold_with_nothing_alive_does_not_wait(self):
        self.processes()
        self.assertEqual(self.check('--hold', code=10).stdout, 'NOTHING_RUNNING\n' * 2)
        self.assertFalse((self.fake / 'sleeps').exists())

    def test_a_dry_hold_reports_a_transition_once(self):
        self.meta()
        self.env['KEEPALIVE_HOLD_SECONDS'] = '1'
        result = self.check('--hold', '--dry-run', code=10)
        self.assertEqual(result.stdout, f'acme/widget#7 completed: Done {PR}\n')
        self.assertFalse(self.ledger.exists())

    def test_usage_and_script_errors_exit_1(self):
        self.assertIn('Usage:', self.check('--help').stdout)
        self.assertIn('Unknown argument', self.check('--bogus', code=1).stderr)
        self.env['KEEPALIVE_POLL_SECONDS'] = 'soon'
        self.check('--hold', code=1)
        del self.env['KEEPALIVE_POLL_SECONDS']
        (self.fake / 'pgrep-fails').touch()
        self.assertIn('pgrep failed', self.check(code=1).stderr)
        (self.fake / 'pgrep-fails').unlink()
        self.env['CLAUDE_SESSIONS_DIR'] = str(self.path / 'missing')
        self.check(code=1)
        self.assertFalse((self.path / 'missing').exists())


if __name__ == '__main__':
    unittest.main()
