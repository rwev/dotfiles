"""Run the Claude issue runner against fake claude and gh commands."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / '.claude/claude-issue-runner.sh'
URL = 'https://github.com/acme/widget/issues/7'
PR = 'https://github.com/acme/widget/pull/8'
REPO_URL = 'https://github.com/acme/widget.git'
BEFORE, AFTER = '2000-01-01T00:00:00Z', '2999-01-01T00:00:00Z'
UNLINKED = '{"closedByPullRequestsReferences":[]}'

# Each call takes the next numbered reply and records its arguments, folder, and prompt.
FAKE_CLAUDE = r'''#!/bin/bash
n=$(( $(ls "$FAKE" | grep -c '\.args$') + 1 ))
printf '%s\n' "$@" > "$FAKE/$n.args"
pwd -P > "$FAKE/$n.cwd"
printf '%s' "$CLAUDE_CODE_SUBAGENT_MODEL" > "$FAKE/$n.subagent"
cat > "$FAKE/$n.prompt"
[[ ! -f "$FAKE/$n.sh" ]] || source "$FAKE/$n.sh"
cat "$FAKE/$n.reply"
exit "$(cat "$FAKE/$n.exit")"
'''

FAKE_GH = r'''#!/bin/bash
[[ ! -f "$FAKE/gh-fails" ]] || { echo 'gh: offline' >&2; exit 1; }
case "$1 $2" in
  'pr view')
    [[ ! -f "$FAKE/merged-at" ]] || FAKE_PR_MERGED_AT="$(cat "$FAKE/merged-at")"
    printf '{"state":"%s","mergedAt":"%s"}' "$FAKE_PR_STATE" "$FAKE_PR_MERGED_AT" ;;
  'repo clone')
    echo clone >> "$FAKE/clones"
    open-files $$ >> "$FAKE/clone.fds"
    [[ ! -f "$FAKE/slow-clone" ]] || sleep 1
    git clone -q "$FAKE/../origin.git" "$4" || exit 1
    git -C "$4" config remote.origin.url "https://github.com/$3.git"
    git -C "$4" config "url.$FAKE/../origin.git.insteadOf" "https://github.com/$3.git" ;;
  *) exit 9 ;;
esac
'''

# It runs as a child of the listed shell, because lsof closes its own extra descriptors.
FAKE_OPEN_FILES = r'''#!/bin/bash
ls -l "/proc/$1/fd" 2>/dev/null || lsof -a -d 0-255 -p "$1"
'''


class IssueRunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='issue-runner-')
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.sessions = self.path / 'sessions'
        self.fake = self.path / 'fake'
        self.base = self.path / 'work/widget'
        for folder in [self.sessions, self.fake, self.path / 'bin', self.path / 'work']:
            folder.mkdir()
        for name, body in [('claude', FAKE_CLAUDE), ('gh', FAKE_GH), ('open-files', FAKE_OPEN_FILES)]:
            (self.path / 'bin' / name).write_text(body)
            (self.path / 'bin' / name).chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'GIT_'))}
        self.env.update({
            'PATH': f"{self.path / 'bin'}:{os.environ['PATH']}", 'HOME': str(self.path),
            'CLAUDE_BIN': str(self.path / 'bin/claude'), 'CLAUDE_SESSIONS_DIR': str(self.sessions),
            'CLAUDE_WORKSPACE_DIR': str(self.path / 'work'), 'FAKE': str(self.fake),
            'FAKE_PR_STATE': 'OPEN', 'FAKE_PR_MERGED_AT': BEFORE,
            'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.com',
            'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.com',
        })
        self.git('init', '-q', '-b', 'main', 'seed')
        self.git('-C', 'seed', 'commit', '-q', '--allow-empty', '-m', 'one')
        self.git('clone', '-q', '--bare', 'seed', 'origin.git')
        self.git('clone', '-q', 'origin.git', str(self.base))
        self.git('-C', str(self.base), 'config', 'remote.origin.url', REPO_URL)
        self.git('-C', str(self.base), 'config', f"url.{self.path / 'origin.git'}.insteadOf", REPO_URL)
        self.meta = self.sessions / 'acme--widget-7.json'

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.path, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def reply(self, number=1, raw=None, exit_code=0, script=None, report=None, **fields):
        result = {'type': 'result', 'is_error': False, 'stop_reason': 'end_turn', 'result': 'Done.',
                  'structured_output': {'outcome': 'completed', 'summary': 'Did it.', 'pr_url': PR, **(report or {})},
                  **fields}
        (self.fake / f'{number}.reply').write_text(json.dumps(result) if raw is None else raw)
        (self.fake / f'{number}.exit').write_text(str(exit_code))
        if script:
            (self.fake / f'{number}.sh').write_text(script)

    def run_runner(self, *args, code=0):
        result = subprocess.run(['bash', str(RUNNER), *args], env=self.env, cwd=self.path,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def fresh(self, *args, code=0):
        return self.run_runner('--repo', 'acme/widget', '--issue', '7', *args, code=code)

    def resume(self, *args, code=0):
        return self.run_runner('--resume', str(self.meta), *args, code=code)

    def saved(self):
        return json.loads(self.meta.read_text())

    def flag(self, number, name):
        args = self.call(number, 'args').splitlines()
        return args[args.index(name) + 1]

    def call(self, number, kind):
        return (self.fake / f'{number}.{kind}').read_text()

    def push(self):
        self.git('-C', 'seed', 'commit', '-q', '--allow-empty', '-m', 'more')
        self.git('-C', 'seed', 'push', '-q', str(self.path / 'origin.git'), 'main')
        return self.git('-C', 'seed', 'rev-parse', 'HEAD')

    def head(self):
        return self.git('-C', str(self.base), 'rev-parse', 'HEAD')

    def start(self, issue='7', runner=RUNNER):
        process = subprocess.Popen(
            ['bash', str(runner), '--repo', 'acme/widget', '--issue', issue], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        return process

    def wait_for(self, path):
        deadline = time.monotonic() + 15
        while not path.exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def test_an_issue_run_reports_one_json_object(self):
        self.reply()
        out = json.loads(self.fresh('--task', 'Keep it small').stdout)
        self.assertEqual(out, self.saved())
        self.assertEqual((out['meta'], out['status'], out['repo'], out['issues'], out['pr_url'], out['summary']),
                         (str(self.meta), 'completed', 'acme/widget', [7], PR, 'Did it.'))
        self.assertEqual(self.flag(1, '--model'), 'opus')
        self.assertEqual(self.flag(1, '--effort'), 'high')
        self.assertEqual(self.flag(1, '--session-id'), out['session_id'])
        self.assertRegex(out['session_id'], r'^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
        self.assertEqual(self.flag(1, '--output-format'), 'json')
        self.assertEqual(self.flag(1, '--permission-prompts'), 'none')
        self.assertEqual(json.loads(self.flag(1, '--settings')),
                         {'env': {'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS': '0'}})
        schema = json.loads(self.call(1, 'args').split('--json-schema\n')[1].split('\n--append-system-prompt')[0])
        self.assertEqual(schema['properties']['outcome']['enum'], ['completed', 'needs_input', 'stopped'])
        self.assertIn('pr_url', schema['required'])
        self.assertIn('--dangerously-skip-permissions', self.call(1, 'args'))
        self.assertIn('Never merge a pull request.', self.call(1, 'args'))
        self.assertEqual(self.call(1, 'subagent'), 'sonnet')
        self.assertEqual(self.call(1, 'prompt'), f'/my-pickup-ticket {URL}\n\nKeep it small\n')

    def test_several_issues_are_one_batch(self):
        self.reply()
        out = json.loads(self.run_runner('--repo', 'acme/widget', '--issue', '9', '--issue', '7',
                                         '--issue', '9').stdout)
        self.assertEqual((out['issues'], out['meta']), ([7, 9], str(self.meta)))
        other = URL.replace('/7', '/9')
        self.assertEqual(self.call(1, 'prompt'), f'/my-pickup-ticket {URL} {other}\n')

    def test_a_task_alone_is_the_prompt(self):
        self.reply(report={'pr_url': None})
        out = json.loads(self.run_runner('--repo', 'acme/widget', '--task', '/my-research why').stdout)
        self.assertEqual(self.call(1, 'prompt'), '/my-research why\n')
        self.assertEqual((out['issues'], out['status'], out['note']), ([], 'completed', 'No pull request'))
        self.assertNotIn('pr_url', out)
        self.assertRegex(Path(out['meta']).name, r'^acme--widget-task-.+\.json$')
        self.reply(2, report={'pr_url': None})
        resumed = json.loads(self.run_runner('--resume', out['meta']).stdout)
        self.assertEqual((resumed['issues'], resumed['status']), ([], 'completed'))

    def test_outcomes(self):
        cases = [
            ('needs_input', {'outcome': 'needs_input', 'questions': ['Which?']}, 20, 'needs_input'),
            ('questions win', {'questions': ['Which?']}, 20, 'needs_input'),
            ('stopped', {'outcome': 'stopped'}, 20, 'stopped'),
            ('completed', {}, 0, 'completed'),
        ]
        for number, (name, report, code, status) in enumerate(cases, 1):
            with self.subTest(name):
                self.reply(number, report=report)
                self.fresh(code=code)
                self.assertEqual(self.saved()['status'], status)
                self.assertEqual(self.saved().get('questions'), report.get('questions'))

    def test_a_reported_pull_request_is_checked(self):
        other = 'https://github.com/other/widget/pull/8'
        cases = [(PR, 'OPEN', BEFORE, False, 0), (PR, 'MERGED', AFTER, False, 0),
                 (PR.replace('acme/widget', 'Acme/Widget'), 'OPEN', BEFORE, False, 0),
                 (PR, 'MERGED', BEFORE, False, 20), (PR, 'CLOSED', AFTER, False, 20),
                 (other, 'OPEN', BEFORE, False, 20), (PR + '/files', 'OPEN', BEFORE, False, 20),
                 (PR, 'OPEN', BEFORE, True, 20)]
        for number, (url, state, merged, offline, code) in enumerate(cases, 1):
            with self.subTest(url=url, state=state, merged=merged, offline=offline):
                self.env.update(FAKE_PR_STATE=state, FAKE_PR_MERGED_AT=merged)
                if offline:
                    (self.fake / 'gh-fails').touch()
                self.reply(number, report={'pr_url': url})
                self.fresh(code=code)
                self.assertEqual(self.saved()['status'], 'completed' if code == 0 else 'stopped')
                self.assertIn(url, self.saved()['note'])

    def test_background_wait_limit_comes_from_the_environment(self):
        self.env['CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS'] = '5000'
        self.reply()
        self.fresh()
        args = self.call(1, 'args').splitlines()
        self.assertEqual(json.loads(args[args.index('--settings') + 1]),
                         {'env': {'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS': '5000'}})

    def test_classification(self):
        limit = "You've hit your 5-hour limit · resets 12:30pm"
        cases = [
            ('rate limit', dict(is_error=True, api_error_status=429, result=limit, exit_code=1),
             42, 'paused_usage_limit', limit),
            ('is_error', dict(is_error=True, result='API Error: 500'), 1, 'error', 'API Error: 500'),
            ('refusal', dict(stop_reason='refusal'), 1, 'error', 'opus refused the request'),
            ('exit code', dict(exit_code=3), 1, 'error', 'claude exit code 3'),
            ('no structured output', dict(structured_output=None), 1, 'error', 'Done.'),
            ('empty', dict(raw=''), 1, 'error', 'claude exit code 0'),
            ('not JSON', dict(raw='No conversation found'), 1, 'error', 'No conversation found'),
            ('wrong JSON', dict(raw='[]'), 1, 'error', 'claude exit code 0'),
        ]
        for number, (name, fields, code, status, note) in enumerate(cases, 1):
            with self.subTest(name):
                self.reply(number, **fields)
                self.fresh(code=code)
                self.assertEqual(self.saved()['status'], status)
                self.assertIn(note, self.saved()['note'])

    def test_a_resume_continues_the_session(self):
        self.reply(report={'outcome': 'needs_input', 'questions': ['Which?']})
        self.fresh('--model', 'sonnet', '--effort', 'medium', code=20)
        asked = self.saved()
        self.reply(2)
        self.resume('--task', '1: A\n2: B, but keep `x`.')
        self.assertEqual(self.call(2, 'prompt'), '1: A\n2: B, but keep `x`.\n')
        self.assertEqual(self.flag(2, '--resume'), asked['session_id'])
        self.assertNotIn('--session-id', self.call(2, 'args'))
        self.assertEqual((self.flag(2, '--model'), self.flag(2, '--effort')), ('sonnet', 'medium'))
        self.assertEqual(self.call(2, 'cwd').strip(), str(self.base))
        done = self.saved()
        self.assertEqual((done['status'], done['session_id'], done['issues']),
                         ('completed', asked['session_id'], [7]))
        self.assertNotIn('questions', done)
        self.reply(3)
        self.resume()
        self.assertEqual(self.call(3, 'prompt'), 'Continue the run.\n')

    def test_logs_of_earlier_runs_stay(self):
        for number in [1, 2]:
            self.reply(number, result=f'run {number}')
            self.fresh()
        logs = sorted(self.sessions.glob('acme--widget-7-*-run.json'))
        for log in logs:
            self.assertRegex(log.name, r'^acme--widget-7-\d{8}T\d{6}\.\d{3}Z-run\.json$')
        self.assertEqual([json.loads(log.read_text())['result'] for log in logs], ['run 1', 'run 2'])
        self.assertEqual(self.saved()['run_log'], str(logs[1]))

    def test_lock_rejects_a_second_run(self):
        with open(self.sessions / 'acme--widget-7.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn('Another run holds the lock', self.fresh(code=1).stderr)
            result = self.run_runner('--repo', 'acme/widget', '--issue', '3', '--issue', '7', code=1)
            self.assertIn('Another run holds the lock', result.stderr)
        self.assertFalse(self.meta.exists())

    def test_a_run_keeps_its_lock_while_claude_works(self):
        self.reply(script='touch "$FAKE/working"; '
                          'for _ in {1..300}; do [[ ! -f "$FAKE/release" ]] || break; sleep 0.1; done')
        process = self.start()
        # Cleanups run last first, so a failed check still releases claude and waits for the run.
        self.addCleanup(process.wait, 30)
        self.addCleanup((self.fake / 'release').touch)
        self.wait_for(self.fake / 'working')
        self.assertIn('Another run holds the lock', self.fresh(code=1).stderr)
        (self.fake / 'release').touch()
        out = process.communicate(timeout=30)[0]
        self.assertEqual(process.returncode, 0, out)

    def test_a_lock_failure_is_not_called_another_run(self):
        for name in ['flock', 'lockf']:
            (self.path / 'bin' / name).write_text('#!/bin/bash\nexit 64\n')
            (self.path / 'bin' / name).chmod(0o755)
        self.reply()
        error = self.fresh(code=1).stderr
        self.assertIn('Cannot lock', error)
        self.assertNotIn('Another run holds the lock', error)
        self.assertFalse((self.fake / '1.args').exists())

    def test_termination_stops_claude_and_updates_the_status(self):
        self.reply(script='echo $$ > "$FAKE/pid.tmp"; mv "$FAKE/pid.tmp" "$FAKE/pid"; exec sleep 30')
        process = subprocess.Popen(['bash', str(RUNNER), '--repo', 'acme/widget', '--issue', '7'],
                                   env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        self.wait_for(self.fake / 'pid')
        self.assertEqual(self.saved()['status'], 'running')
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(15), 1)
        self.assertEqual(self.saved()['status'], 'interrupted')
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.fake / 'pid').read_text()), 0)

    def test_checkout_fast_forwards_only_when_clean_on_the_default_branch(self):
        for number in range(1, 4):
            self.reply(number)
        tip = self.push()
        self.fresh()
        self.assertEqual(self.head(), tip)
        self.push()
        (self.base / 'dirty').touch()
        self.fresh()
        self.assertEqual(self.head(), tip)
        (self.base / 'dirty').unlink()
        self.git('-C', str(self.base), 'switch', '-q', '-c', 'topic')
        self.fresh()
        self.assertEqual(self.head(), tip)

    def test_missing_checkout_is_cloned(self):
        self.base.rename(self.path / 'moved')
        self.reply()
        self.fresh()
        self.assertEqual(self.call(1, 'cwd').strip(), str(self.base))

    def test_a_fetch_failure_is_a_warning_with_the_error(self):
        self.push()
        (self.base / '.git/refs/remotes/origin/main.lock').touch()
        self.reply()
        self.assertRegex(self.fresh().stderr,
                         r'(?s)cannot lock ref.*Warning: cannot fetch acme/widget')

    def test_a_folder_that_is_not_a_clone_of_the_repo_stops_the_run(self):
        def check():
            result = self.fresh(code=1)
            self.assertIn(f'{self.base} is not a clone of acme/widget', result.stderr)
            self.assertEqual(self.saved()['status'], 'error')
            self.assertFalse((self.fake / '1.args').exists())

        self.reply()
        self.git('-C', str(self.base), 'config', 'remote.origin.url', 'https://github.com/other/widget.git')
        check()
        shutil.rmtree(self.base)
        self.base.mkdir()
        check()

    def test_two_first_runs_clone_once(self):
        shutil.rmtree(self.base)
        (self.fake / 'slow-clone').touch()
        for number in [1, 2]:
            self.reply(number, script='open-files $$ >> "$FAKE/claude.fds"')
        processes = [self.start('7'), self.start('9')]
        for process in processes:
            out = process.communicate(timeout=30)[0]
            self.assertEqual(process.returncode, 0, out)
        self.assertEqual((self.fake / 'clones').read_text(), 'clone\n')
        for name, listing, runs in [('gh', 'clone.fds', 1), ('claude', 'claude.fds', 2)]:
            with self.subTest(name):
                open_files = (self.fake / listing).read_text()
                # Each fake holds its own script open, so an empty or failed listing cannot pass.
                self.assertEqual(open_files.count(str(self.path / 'bin' / name)), runs)
                self.assertNotIn('.lock', open_files)

    def test_a_failed_clone_lock_stops_the_run(self):
        def check():
            self.fresh(code=1)
            self.assertEqual(self.saved()['status'], 'error')
            self.assertFalse(self.base.exists())

        # The fake acts only on the clone lock descriptor, so each failure is tested alone.
        command = 'lockf' if sys.platform == 'darwin' else 'flock'
        (self.path / 'bin' / command).write_text(f'''#!/bin/bash
[[ "${{!#}}" != 9 ]] || exit "$CLONE_LOCK_EXIT"
exec {shutil.which(command)} "$@"
''')
        (self.path / 'bin' / command).chmod(0o755)
        shutil.rmtree(self.base)
        self.reply()
        lock = self.sessions / 'acme--widget.clone.lock'
        lock.mkdir()
        self.env['CLONE_LOCK_EXIT'] = '0'
        check()
        lock.rmdir()
        self.env['CLONE_LOCK_EXIT'] = '1'
        check()

    def test_a_short_shared_lock_does_not_fail_a_run(self):
        self.reply()
        with open(self.sessions / 'acme--widget-7.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            process = self.start()
            time.sleep(0.5)
        out = process.communicate(timeout=30)[0]
        self.assertEqual(process.returncode, 0, out)

    def test_a_failed_last_write_saves_interrupted(self):
        (self.path / 'bin/mv').write_text(f'''#!/bin/bash
[[ ! -f "$FAKE/mv-fails" ]] || {{ rm "$FAKE/mv-fails"; exit 1; }}
exec {shutil.which('mv')} "$@"
''')
        (self.path / 'bin/mv').chmod(0o755)
        self.reply(script='touch "$FAKE/mv-fails"')
        self.fresh(code=1)
        self.assertEqual(self.saved()['status'], 'interrupted')

    def test_a_shell_error_does_not_exit_zero(self):
        # Unlike a failed command, an unset variable can leave Bash 3.2 with exit status 0.
        (self.path / 'hook.sh').write_text(
            'mv() { [[ ! -f "$FAKE/mv-fails" ]] || { rm "$FAKE/mv-fails"; : "$never_set"; }; command mv "$@"; }\n')
        self.env['BASH_ENV'] = str(self.path / 'hook.sh')
        self.reply(script='touch "$FAKE/mv-fails"')
        self.fresh(code=1)
        self.assertEqual(self.saved()['status'], 'interrupted')

    def test_invalid_usage_fails_before_claude(self):
        bad = self.sessions / 'bad.json'
        bad.write_text('')
        no_session = self.sessions / 'no-session.json'
        no_session.write_text('{"repo":"acme/widget","issues":[7]}')
        for args in [[], ['--repo', 'acme/widget'], ['--task', 'x'],
                     ['--repo', 'acme/widget', '--issue', ''], ['--repo', 'widget', '--issue', '7'],
                     ['--repo', 'acme/widget', '--issue', '7x'], ['--nope'], ['--issue'],
                     ['--resume', str(self.meta)], ['--resume', str(bad)], ['--resume', str(no_session)],
                     ['--resume', str(no_session), '--issue', '7']]:
            with self.subTest(args):
                self.assertNotEqual(self.run_runner(*args, code=1).stderr, '')
        self.assertEqual(list(self.fake.iterdir()), [])
        self.assertIn('--resume', self.run_runner('--help').stdout)


if __name__ == '__main__':
    unittest.main()
