"""Run the keepalive check against a fake proc folder and a temporary sessions folder."""
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / '.claude/keepalive-check.sh'
PR = 'https://github.com/acme/widget/pull/8'
RUNNER_LINE = 'bash /workspace/scripts/claude-issue-runner.sh --repo acme/widget --issue 7'

FAKE_SLEEP = r'''#!/bin/bash
echo "$1" >> "$FAKE/sleeps"
[[ ! -f "$FAKE/during-hold.sh" ]] || source "$FAKE/during-hold.sh"
exec /bin/sleep "$1"
'''

# A test can change the metadata at the moment the script tests a run lock.
FAKE_FLOCK = r'''#!/bin/bash
[[ "$1" != -n || ! -f "$FAKE/at-lock-test.sh" ]] || source "$FAKE/at-lock-test.sh"
PATH="${PATH#*:}" exec flock "$@"
'''


@unittest.skipUnless(sys.platform.startswith('linux'), 'the keepalive check runs only on Linux')
class KeepaliveCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='keepalive-check-')
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.sessions = self.path / 'sessions'
        self.fake = self.path / 'fake'
        self.proc = self.path / 'proc'
        for folder in [self.sessions, self.fake, self.path / 'bin']:
            folder.mkdir()
        for name, body in [('flock', FAKE_FLOCK), ('sleep', FAKE_SLEEP)]:
            (self.path / 'bin' / name).write_text(body)
            (self.path / 'bin' / name).chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'KEEPALIVE'))}
        self.env.update({
            'PATH': f"{self.path / 'bin'}:{os.environ['PATH']}", 'HOME': str(self.path),
            'CLAUDE_SESSIONS_DIR': str(self.sessions), 'FAKE': str(self.fake),
            'KEEPALIVE_PROC_DIR': str(self.proc),
            'KEEPALIVE_HOLD_SECONDS': '20', 'KEEPALIVE_POLL_SECONDS': '1',
        })
        self.ledger = self.sessions / 'keepalive-notified.tsv'
        self.processes(RUNNER_LINE)

    def processes(self, *commands, cwd=None):
        """Fill the fake proc folder. A command is a shell-style string or an argv list."""
        shutil.rmtree(self.proc, ignore_errors=True)
        self.proc.mkdir()
        for pid, argv in enumerate(commands, start=100):
            if isinstance(argv, str):
                argv = shlex.split(argv)
            (self.proc / str(pid)).mkdir()
            (self.proc / str(pid) / 'cmdline').write_bytes(
                ''.join(f'{arg}\0' for arg in argv).encode())
            if cwd:
                (self.proc / str(pid) / 'cwd').symlink_to(cwd)

    def meta(self, issue=7, status='completed', note='Done', pr_url=PR, name=None, updated_at=None):
        fields = {'repo': 'acme/widget', 'issue': issue, 'status': status, 'note': note}
        if pr_url is not None:
            fields['pr_url'] = pr_url
        if updated_at is not None:
            fields['updated_at'] = updated_at
        (self.sessions / (name or f'acme--widget-{issue}.json')).write_text(json.dumps(fields))

    def check(self, *args, code=0):
        result = subprocess.run(['bash', str(CHECK), *args], env=self.env, cwd=self.path,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def rows(self):
        """Name, status, and URL of each ledger row."""
        return ['\t'.join(line.split('\t')[:3]) for line in self.ledger.read_text().splitlines()]

    def row(self, status, pr_url=PR, issue=7):
        return f'acme--widget-{issue}.json\t{status}\t{pr_url}'

    def box(self, status):
        return f'box\t{status}\t'

    def assert_alive(self, expected=True):
        self.assertEqual(self.check('--dry-run', code=0 if expected else 10).stdout,
                         '' if expected else 'NOTHING_RUNNING\n')

    def lock(self, issue=7, held=False):
        path = self.sessions / f'acme--widget-{issue}.lock'
        path.touch()
        if held:
            handle = path.open()
            self.addCleanup(handle.close)
            fcntl.flock(handle, fcntl.LOCK_EX)

    def snapshot(self):
        return {path.name: path.read_bytes() for path in self.sessions.iterdir()}

    def during_hold(self, script):
        (self.fake / 'during-hold.sh').write_text(script)

    def sleeps(self):
        path = self.fake / 'sleeps'
        return path.read_text().split() if path.exists() else []

    def finish_one_run_per_sleep(self, *issues):
        for count, issue in enumerate(issues, start=1):
            self.meta(issue=issue, pr_url=None, name=f'next-{count}')
        self.during_hold(
            f'n=$(wc -l < "$FAKE/sleeps"); [[ ! -f "{self.sessions}/next-$n" ]] || '
            f'mv "{self.sessions}/next-$n" "{self.sessions}/acme--widget-$((n + 100)).json"')

    def test_a_transition_is_reported_once(self):
        self.meta()
        self.assertEqual(self.check(code=10).stdout, f'acme/widget#7 completed: Done {PR}\n')
        self.assertEqual(self.rows(), [self.row('completed')])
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

    def test_a_lost_run_is_reported_once_while_something_holds_its_lock(self):
        self.processes()
        self.meta(status='running', updated_at='2026-12-30T01:00:00Z')
        self.lock()
        self.assertIn('acme/widget#7 lost:', self.check(code=10).stdout)
        with (self.sessions / 'acme--widget-7.lock').open() as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.check().stdout, '')
        self.meta(status='running', updated_at='2026-12-30T02:00:00Z')
        self.assertIn('acme/widget#7 lost:', self.check(code=10).stdout)

    def test_a_merge_by_post_merge_is_recorded_without_a_report(self):
        path = self.sessions / 'acme--widget-7.json'
        self.ledger.write_text(self.row('completed') + '\n' + self.box('idle') + '\n')
        self.processes()
        self.meta(status='merged', updated_at='2026-12-30T01:00:00Z')
        path.write_text(json.dumps({**json.loads(path.read_text()), 'post_merge': True}))
        for _ in range(2):
            self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('completed'), self.box('idle'), self.row('merged')])
        columns = self.ledger.read_text().splitlines()[-1].split('\t')
        self.assertEqual(columns[3], '2026-12-30T01:00:00Z')
        self.assertRegex(columns[4], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')

    def test_post_merge_hides_only_the_merged_status(self):
        self.meta()
        path = self.sessions / 'acme--widget-7.json'
        path.write_text(json.dumps({**json.loads(path.read_text()), 'post_merge': True}))
        self.assertIn('acme/widget#7 completed:', self.check(code=10).stdout)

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

    def test_a_file_with_text_after_its_object_is_skipped(self):
        self.meta()
        path = self.sessions / 'acme--widget-7.json'
        path.write_text(path.read_text() + ' garbage')
        result = self.check()
        self.assertEqual(result.stdout, '')
        self.assertIn('acme--widget-7.json', result.stderr)
        self.assertEqual(self.ledger.read_text(), '')

    def test_a_meta_with_only_issue_number_is_reported(self):
        (self.sessions / 'acme--widget-7.json').write_text(json.dumps(
            {'repo': 'acme/widget', 'issue_number': 7, 'status': 'completed', 'note': 'Done'}))
        self.assertEqual(self.check(code=10).stdout, 'acme/widget#7 completed: Done\n')

    def test_a_url_in_the_note_is_not_printed_twice(self):
        url = 'https://github.com/acme/widget/pull/2'
        for note, appended in [
            (f'See {url}', False),
            (f'See {url}. Done', False),
            (f'({url})', False),
            (f'See {url}5', True),
            (f'See {url}/files', True),
            (f'See {url}5 and {url}', False),
            (f"{'x' * 200} {url}", True),
            (f"{'x' * (200 - len(url))}{url} more", False),
            (f"{'x' * (200 - len(url))}{url}5", True),
            (f"{'x' * (201 - len(url))}{url}", True),
        ]:
            with self.subTest(note=note):
                self.ledger.unlink(missing_ok=True)
                self.meta(note=note, pr_url=url)
                self.assertEqual(self.check(code=10).stdout,
                                 f'acme/widget#7 completed: {note[:200]}'
                                 + (f' {url}' if appended else '') + '\n')

    def test_the_oldest_metadata_is_reported_first(self):
        for issue, mtime in [(7, 3000), (8, 1000), (9, 2000)]:
            self.meta(issue=issue, pr_url=None)
            os.utime(self.sessions / f'acme--widget-{issue}.json', (mtime, mtime))
        self.assertEqual([line.split()[0] for line in self.check(code=10).stdout.splitlines()],
                         ['acme/widget#8', 'acme/widget#9', 'acme/widget#7'])

    def test_a_linked_sessions_folder_is_read(self):
        self.meta()
        (self.path / 'link').symlink_to(self.sessions)
        self.env['CLAUDE_SESSIONS_DIR'] = str(self.path / 'link')
        self.assertIn('acme/widget#7 completed', self.check(code=10).stdout)

    def test_a_ledger_row_has_five_columns(self):
        self.meta(updated_at='2026-12-30T01:00:00Z', pr_url=None)
        self.check(code=10)
        columns = self.ledger.read_text().rstrip('\n').split('\t')
        self.assertEqual(columns[:4],
                         ['acme--widget-7.json', 'completed', '', '2026-12-30T01:00:00Z'])
        self.assertRegex(columns[4], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(len(columns), 5)
        self.assertEqual(self.check().stdout, '')

    def test_a_new_updated_at_is_reported_again(self):
        self.meta(status='needs_input', updated_at='2026-12-30T01:00:00Z')
        self.check(code=10)
        self.assertEqual(self.check().stdout, '')
        self.meta(status='needs_input', updated_at='2026-12-30T02:00:00Z')
        self.assertIn('needs_input', self.check(code=10).stdout)
        self.assertEqual(self.check().stdout, '')
        self.meta(status='needs_input')
        self.assertEqual(self.check().stdout, '')

    def test_an_old_row_gives_no_repeat_and_takes_the_update_time(self):
        old = f"{self.row('completed')}\n{self.row('completed', issue=9)}\n" * 2
        self.ledger.write_text(old)
        for issue in (7, 9):
            self.meta(issue=issue, updated_at='2026-12-30T01:00:00Z')
        for _ in range(2):
            self.assertEqual(self.check().stdout, '')
            added = self.ledger.read_text()[len(old):].splitlines()
            self.assertEqual(sorted(line.split('\t')[0] for line in added),
                             ['acme--widget-7.json', 'acme--widget-9.json'])
            self.assertEqual({line.split('\t')[3] for line in added}, {'2026-12-30T01:00:00Z'})
        self.meta(updated_at='2026-12-30T02:00:00Z')
        self.assertEqual(self.check(code=10).stdout, f'acme/widget#7 completed: Done {PR}\n')

    def test_an_old_running_row_takes_no_update_time(self):
        self.ledger.write_text(self.row('running') + '\n')
        self.meta(status='running', updated_at='2026-12-30T01:00:00Z')
        self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('running')])

    def test_checks_at_the_same_time_report_a_change_once(self):
        for issue in range(20, 40):
            self.meta(issue=issue, status='running')
        self.check()
        self.meta()
        processes = [subprocess.Popen(['bash', str(CHECK)], env=self.env, cwd=self.path,
                                      stdout=subprocess.PIPE, text=True) for _ in range(6)]
        outputs = [process.communicate(timeout=30)[0] for process in processes]
        self.assertEqual(sorted(outputs), [''] * 5 + [f'acme/widget#7 completed: Done {PR}\n'])
        self.assertEqual(self.rows().count(self.row('completed')), 1)

    def test_a_run_with_a_free_lock_is_lost(self):
        self.meta(status='running')
        self.lock()
        self.assertEqual(self.check(code=10).stdout,
                         'acme/widget#7 lost: its runner ended and left the status running '
                         f'{PR}\n')
        self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('lost')])
        self.lock(held=True)
        self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.rows(), [self.row('lost'), self.row('running')])
        self.meta()
        self.assertIn('acme/widget#7 completed', self.check(code=10).stdout)

    def test_a_run_without_a_free_lock_is_running(self):
        self.meta(status='running')
        self.meta(issue=9, status='running')
        self.lock(issue=9, held=True)
        self.assertEqual(self.check().stdout, '')
        self.assertEqual(sorted(self.rows()),
                         [self.row('running', issue=7), self.row('running', issue=9)])

    def test_a_run_that_ends_during_the_lock_test_is_not_lost(self):
        self.meta()
        done = self.sessions / 'acme--widget-7.json'
        final = done.read_text()
        self.meta(status='running')
        self.lock()
        (self.fake / 'at-lock-test.sh').write_text(
            f"printf '%s' {shlex.quote(final)} > '{done}'\n")
        self.assertEqual(self.check(code=10).stdout, f'acme/widget#7 completed: Done {PR}\n')

    def test_nothing_running(self):
        self.processes()
        self.assertEqual(self.check(code=10).stdout, 'NOTHING_RUNNING\n')
        self.meta()
        self.assertEqual(self.check(code=10).stdout,
                         f'acme/widget#7 completed: Done {PR}\nNOTHING_RUNNING\n')
        self.assertEqual(self.rows(), [self.box('idle'), self.row('completed')])
        self.processes('/bin/bash /tmp/merge-when-green.sh 8')
        self.assertEqual(self.check().stdout, '')

    def test_idle_is_reported_once(self):
        self.processes()
        self.assertEqual(self.check(code=10).stdout, 'NOTHING_RUNNING\n')
        for _ in range(2):
            self.assertEqual(self.check().stdout, '')
        self.assertEqual(self.check('--remind', code=10).stdout, 'NOTHING_RUNNING\n')
        self.assertEqual(self.rows(), [self.box('idle')])
        self.processes(RUNNER_LINE)
        for args in [[], ['--remind']]:
            self.assertEqual(self.check(*args).stdout, '')
        self.assertEqual(self.rows(), [self.box('idle'), self.box('active')])
        self.processes()
        self.assertEqual(self.check(code=10).stdout, 'NOTHING_RUNNING\n')
        self.assertEqual(self.rows(), [self.box('idle'), self.box('active'), self.box('idle')])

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
            f'/bin/bash {self.sessions}/queue-dec30.sh',
            f'bash -e {self.sessions}/resume-0855.sh',
            f'{self.sessions}/start-arc-85.sh',
            f'bash {self.sessions}/slate-44-queue.sh',
            '/bin/bash ./merge-when-green.sh 12',
            'bash -euo pipefail /any/where/merge-when-green.sh',
            'merge-when-green.sh 12',
            'bash -- /x/merge-when-green.sh',
            'bash -e -- /x/merge-when-green.sh',
            'bash +e /x/merge-when-green.sh',
            'bash +o pipefail /x/merge-when-green.sh',
            'dash /x/merge-when-green.sh',
            '/usr/bin/zsh -e /x/merge-when-green.sh',
            'ksh /x/merge-when-green.sh',
        ]:
            with self.subTest(cmdline=cmdline):
                self.processes(cmdline)
                self.assert_alive()

    def test_claude_and_gradle_clients_are_found(self):
        for argv in [
            'claude',
            '/home/u/.local/bin/claude --resume abc',
            ['claude', '-p', 'first line\nsecond line daemon --bg-spare'],
            ['/home/u/.local/share/claude/versions/2.1.0', '--continue'],
            'node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js -p hi',
            '/usr/bin/node --no-warnings /x/node_modules/@anthropic-ai/claude-code/cli.mjs',
            ['claude --resume abc'],
            ['claude --resume abc', '', ''],
            'claude bg-spare',
            'claude --model x --bg-spare /tmp/s',
            '/x/claude/versions/2.1.0 --bg-spare /tmp/s',
            'node /usr/local/bin/claude',
            'node --no-warnings /usr/local/bin/claude -p hi',
            'node /x/node_modules/@anthropic-ai/claude-agent-sdk/cli.js -p hi',
            'node /x/node_modules/@anthropic-ai/claude-agent-sdk/cli.mjs',
            'java -Xmx64m -Dorg.gradle.appname=gradlew -classpath '
            '/r/gradle/wrapper/gradle-wrapper.jar org.gradle.wrapper.GradleWrapperMain '
            'assembleRelease',
            '/usr/lib/jvm/bin/java -Dorg.gradle.appname=gradle -jar '
            '/opt/gradle/lib/gradle-gradle-cli-main-9.9.4.jar build',
        ]:
            with self.subTest(argv=argv):
                self.processes(argv)
                self.assert_alive()

    def test_helpers_daemons_and_mentions_of_claude_are_not_counted(self):
        helpers = ['daemon', 'mcp', 'gateway', 'remote-control', 'agents', 'attach', 'logs',
                   'bg-pty-host']
        for argv in [
            *[f'claude {helper}' for helper in helpers],
            '/x/claude/versions/2.1.0 daemon run',
            'node /x/@anthropic-ai/claude-code/cli.js mcp serve',
            '/x/claude/versions/2.1.0 --bg-pty-host /tmp/s -- /x/claude --bg-spare /tmp/s',
            'node /usr/local/bin/claude daemon run',
            'node build.js /x/claude',
            ['claude daemon run'],
            ['claude daemon run', '', ''],
            'vim claude',
            'grep claude',
            'timeout 9 claude',
            'node server.js',
            'java -cp /g/lib/gradle-daemon-main-9.9.4.jar '
            'org.gradle.launcher.daemon.bootstrap.GradleDaemon 9.9.4',
            'java -cp /k/kotlin-compiler.jar org.jetbrains.kotlin.daemon.KotlinCompileDaemon',
        ]:
            with self.subTest(argv=argv):
                self.processes(argv)
                self.assert_alive(False)

    def test_mentions_of_a_name_are_not_counted(self):
        for cmdline in [
            "bash -c 'bash /x/claude-issue-runner.sh --repo a/b'",
            '/bin/bash -c claude-issue-runner.sh',
            "bash -ec 'merge-when-green.sh'",
            'bash -n claude-issue-runner.sh',
            'bash -s claude-issue-runner.sh',
            f'bash -n {self.sessions}/queue-x.sh',
            'vim queue-x.sh',
            f'vim {self.sessions}/queue-x.sh',
            'grep merge-when-green.sh',
            'timeout 9 bash /x/merge-when-green.sh',
            'bash /workspace/scripts/keepalive-check.sh --hold',
            f'bash {self.sessions}/keepalive-check.sh',
            "bash -c 'keepalive-check.sh # claude-issue-runner.sh merge-when-green.sh'",
            'bash /x/not-claude-issue-runner.sh',
            'bash /x/queue-x.sh',
            f'bash {self.sessions}/notes.txt',
            'zsh -c merge-when-green.sh',
            'dash -n /x/merge-when-green.sh',
            'fish /x/merge-when-green.sh',
        ]:
            with self.subTest(cmdline=cmdline):
                self.processes(cmdline)
                self.assert_alive(False)

    def test_a_relative_script_counts_only_in_the_sessions_folder(self):
        for cmdline in ['/bin/bash ./queue-x.sh', 'bash queue-x.sh', 'bash -e resume-x.sh',
                        './start-x.sh']:
            with self.subTest(cmdline=cmdline):
                self.processes(cmdline, cwd=self.sessions)
                self.assert_alive()
                self.processes(cmdline, cwd=self.path)
                self.assert_alive(False)
        self.processes(f'bash {self.sessions.name}/queue-x.sh', cwd=self.path)
        self.assert_alive()
        for cmdline in ['vim queue-x.sh', 'bash -c queue-x.sh', 'bash -n queue-x.sh']:
            with self.subTest(cmdline=cmdline):
                self.processes(cmdline, cwd=self.sessions)
                self.assert_alive(False)

    def test_unreadable_and_vanished_processes_are_skipped(self):
        self.processes([], 'claude', RUNNER_LINE)
        (self.proc / '101' / 'cmdline').unlink()
        (self.proc / '101' / 'cmdline').mkdir()
        (self.proc / '50').mkdir()
        (self.proc / '60').mkdir()
        (self.proc / '60' / 'cmdline').symlink_to(self.path / 'gone')
        result = self.check('--dry-run')
        self.assertEqual((result.stdout, result.stderr), ('', ''))

    def test_a_command_line_of_spaces_is_skipped(self):
        self.processes(['   '], RUNNER_LINE)
        result = self.check('--dry-run')
        self.assertEqual((result.stdout, result.stderr), ('', ''))

    def test_a_real_process_is_found_in_proc(self):
        sleep = shutil.which('sleep', path='/usr/bin:/bin')
        for name, expected in [('claude', True), ('sleep', False)]:
            with self.subTest(name=name):
                process = subprocess.Popen([name, '60'], executable=sleep)
                self.addCleanup(process.wait)
                self.addCleanup(process.kill)
                self.processes()
                (self.proc / str(process.pid)).symlink_to(f'/proc/{process.pid}')
                self.assert_alive(expected)

    def test_a_dry_run_writes_nothing(self):
        self.meta()
        self.meta(issue=9, status='running')
        self.lock(issue=9)
        for ledger in [None, self.row('running', '')]:
            with self.subTest(ledger=ledger):
                if ledger:
                    self.ledger.write_text(ledger)
                before = self.snapshot()
                result = self.check('--dry-run', code=10)
                self.assertIn(f'acme/widget#7 completed: Done {PR}\n', result.stdout)
                self.assertIn('acme/widget#9 lost:', result.stdout)
                self.assertIn('(dry-run) ledger: ' + self.row('completed'), result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_a_dry_run_prints_box_rows_and_writes_none(self):
        self.processes()
        result = self.check('--dry-run', code=10)
        self.assertIn('(dry-run) ledger: ' + self.box('idle'), result.stderr)
        self.assertFalse(self.ledger.exists())

    def test_hold_reports_what_changed_when_the_work_ends(self):
        self.meta(status='running')
        done = self.path / 'done.json'
        done.write_text(json.dumps({'repo': 'acme/widget', 'issue': 7, 'status': 'completed',
                                    'note': 'Done', 'pr_url': PR}))
        self.during_hold(f'rm -rf "{self.proc}"/*; cp "{done}" "{self.sessions}/acme--widget-7.json"')
        start = time.monotonic()
        result = self.check('--hold', code=10)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(result.stdout, f'acme/widget#7 completed: Done {PR}\nNOTHING_RUNNING\n')
        self.assertEqual(self.rows(),
                         [self.row('running'), self.row('completed'), self.box('idle')])

    def test_hold_reports_soon_while_work_runs_and_waits_one_more_poll(self):
        self.finish_one_run_per_sleep(7, 9, 11)
        start = time.monotonic()
        result = self.check('--hold', code=10)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(result.stdout, 'acme/widget#7 completed: Done\n'
                                        'acme/widget#9 completed: Done\nWORK_RUNNING\n')
        self.assertEqual(self.sleeps(), ['1', '1'])

    def test_hold_waits_one_more_poll_after_a_first_report(self):
        self.meta(issue=5, pr_url=None)
        self.finish_one_run_per_sleep(7, 9)
        self.assertEqual(self.check('--hold', code=10).stdout,
                         'acme/widget#5 completed: Done\nacme/widget#7 completed: Done\n'
                         'WORK_RUNNING\n')
        self.assertEqual(self.sleeps(), ['1'])

    def test_hold_waits_for_a_waiter_until_the_time_limit(self):
        self.processes('bash /x/merge-when-green.sh')
        self.env['KEEPALIVE_HOLD_SECONDS'] = '2'
        start = time.monotonic()
        self.assertEqual(self.check('--hold').stdout, '')
        self.assertGreaterEqual(time.monotonic() - start, 1)
        self.assertTrue(self.sleeps())

    def test_hold_with_nothing_alive_reports_it_once(self):
        self.processes()
        self.assertEqual(self.check('--hold', code=10).stdout, 'NOTHING_RUNNING\n')
        self.assertEqual(self.sleeps(), ['1'])

    def test_hold_on_an_idle_box_that_was_reported_is_silent(self):
        self.processes()
        self.check(code=10)
        self.assertEqual(self.check('--hold').stdout, '')
        self.assertEqual(self.sleeps(), [])

    def test_hold_warns_once_about_an_invalid_file(self):
        (self.sessions / 'acme--widget-1.json').write_text('{broken')
        self.env['KEEPALIVE_HOLD_SECONDS'] = '2'
        self.assertEqual(self.check('--hold').stderr.count('acme--widget-1.json'), 1)
        self.assertTrue(self.sleeps())

    def test_a_dry_hold_reports_a_transition_once(self):
        self.meta()
        self.env['KEEPALIVE_HOLD_SECONDS'] = '1'
        result = self.check('--hold', '--dry-run', code=10)
        self.assertEqual(result.stdout, f'acme/widget#7 completed: Done {PR}\nWORK_RUNNING\n')
        self.assertFalse(self.ledger.exists())

    def test_usage_and_script_errors_exit_1(self):
        self.assertIn('Usage:', self.check('--help').stdout)
        self.assertIn('Unknown argument', self.check('--bogus', code=1).stderr)
        self.env['KEEPALIVE_POLL_SECONDS'] = 'soon'
        self.check('--hold', code=1)
        del self.env['KEEPALIVE_POLL_SECONDS']
        for name in ['KEEPALIVE_HOLD_SECONDS', 'KEEPALIVE_POLL_SECONDS']:
            previous = self.env.get(name)
            self.env[name] = '08'
            self.assertIn(f'Invalid {name}', self.check('--hold', code=1).stderr)
            self.env[name] = previous or '1'
        self.env['KEEPALIVE_PROC_DIR'] = str(self.path / 'no-proc')
        self.assertIn('no-proc', self.check(code=1).stderr)
        self.env['KEEPALIVE_PROC_DIR'] = str(self.proc)
        self.env['CLAUDE_SESSIONS_DIR'] = str(self.path / 'missing')
        self.check(code=1)
        self.assertFalse((self.path / 'missing').exists())


if __name__ == '__main__':
    unittest.main()
