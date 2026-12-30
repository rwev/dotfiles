"""Exercise the worktree command from the rules and the cleanup in throwaway repos."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / '.agents/skills/my-worktrees/clean.sh'
LIB = CLEAN.with_name('git-lib.sh')
FAKE_GH = '''#!/usr/bin/env bash
[[ -z "${GH_FAILS:-}" ]] || exit 1
while (($#)); do
  case "$1" in --state) state="$2" ;; --head) head="${2//\\//_}" ;; esac
  shift
done
cat "$MERGED/$head" 2>/dev/null || true
[[ "$state" != closed ]] || cat "$MERGED/$head.closed" 2>/dev/null || true
'''
ADD_WORKTREE = re.search(r'^  (git worktree add .*)$', (ROOT / '.agents/AGENTS.md').read_text(), re.M).group(1)
EVALS = json.loads((ROOT / 'tests/evals/tasks.json').read_text())


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='worktrees-')
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.bin, self.merged = self.tmp / 'bin', self.tmp / 'merged'
        self.bin.mkdir()
        self.merged.mkdir()
        (self.bin / 'gh').write_text(FAKE_GH)
        (self.bin / 'gh').chmod(0o755)
        self.env = {
            'PATH': f'{self.bin}:{os.environ["PATH"]}', 'HOME': str(self.tmp), 'MERGED': str(self.merged),
            'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_RETRY_SECONDS': '0.01',
            **{f'GIT_{who}_{key}': value for who in ('AUTHOR', 'COMMITTER')
               for key, value in (('NAME', 'test'), ('EMAIL', 'test@example.invalid'))},
        }
        self.repo = self.tmp / 'my app'
        self.git('init', '-q', '--bare', '-b', 'main', 'origin.git', cwd=self.tmp)
        self.git('clone', '-q', 'origin.git', 'my app', cwd=self.tmp)
        (self.repo / '.gitignore').write_text('.env\nbuild/\n.claude/worktrees/\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'init')
        self.git('push', '-q', 'origin', 'HEAD:main')
        self.git('remote', 'set-head', 'origin', 'main')

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def worktree(self, name, commit=True, merged=True):
        """Make a worktree with the command that the rules give."""
        path = self.repo / '.claude/worktrees' / name
        subprocess.run(ADD_WORKTREE.replace('<task>', name), shell=True, cwd=self.repo, env=self.env,
                       check=True, capture_output=True)
        if commit:
            (path / f'{name}.txt').write_text('work\n')
            self.git('add', '.', cwd=path)
            self.git('commit', '-qm', name, cwd=path)
        if merged:
            (self.merged / f'worktree-{name}').write_text(self.git('rev-parse', 'HEAD', cwd=path) + '\n')
        return path

    def clean(self, *args, cwd=None, **env):
        return subprocess.run(['bash', str(CLEAN), *args], cwd=cwd or self.repo, env={**self.env, **env},
                              capture_output=True, text=True)

    def local_refs(self):
        return self.git('branch', '--format=%(refname:short)').split()

    def test_removes_a_merged_worktree(self):
        path = self.worktree('done')
        preview = self.clean('--dry-run')
        self.assertIn('would remove', preview.stdout)
        self.assertTrue(path.exists())
        result = self.clean()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(path.exists())
        self.assertEqual(self.local_refs(), ['main'])

    def test_keeps_every_kind_of_unfinished_work(self):
        dirty = self.worktree('dirty')
        (dirty / 'half.txt').write_text('not committed\n')
        ignored = self.worktree('ignored')
        (ignored / '.env').write_text('KEY=only-here\n')
        self.worktree('open', merged=False)
        later = self.worktree('later')
        self.git('commit', '-q', '--allow-empty', '-m', 'after the merge', cwd=later)
        detached = self.repo / '.claude/worktrees/detached'
        self.git('worktree', 'add', '-q', '--detach', str(detached), 'origin/main')
        before = self.local_refs()
        result = self.clean('--closed')
        self.assertEqual(result.returncode, 0, result.stderr)
        for reason in ('uncommitted files', 'ignored file exists only here: .env',
                       'no merged pull request for its last commit'):
            self.assertIn(reason, result.stdout)
        self.assertNotIn('removed', result.stdout)
        self.assertTrue(detached.exists())
        self.assertEqual(self.local_refs(), before)
        self.assertEqual((dirty / 'half.txt').read_text(), 'not committed\n')

    def test_copied_ignored_files_and_build_output_do_not_block(self):
        (self.repo / '.env').write_text('KEY=same\n')
        path = self.worktree('copied')
        shutil.copy(self.repo / '.env', path)
        (path / 'build').mkdir()
        (path / 'build/out.bin').write_text('x')
        self.assertIn('removed', self.clean().stdout)
        self.assertFalse(path.exists())

    def lock(self, path, pid):
        self.git('worktree', 'lock', '--reason', f'claude session {path.name} (pid {pid} start 123)', str(path))

    def ended_pid(self):
        process = subprocess.Popen(['true'])
        process.wait()
        return process.pid

    def test_locked_worktree_needs_closed(self):
        path = self.worktree('locked')
        self.lock(path, self.ended_pid())
        self.assertIn('locked, run again with --closed', self.clean().stdout)
        self.assertTrue(path.exists())
        self.assertIn('would remove', self.clean('--closed', '--dry-run').stdout)
        self.assertIn('locked', self.git('worktree', 'list', '--porcelain'))
        self.assertIn('removed', self.clean('--closed').stdout)
        self.assertFalse(path.exists())

    def test_closed_keeps_a_lock_that_can_still_be_in_use(self):
        sessions = self.tmp / '.claude/sessions'
        sessions.mkdir(parents=True)
        running, recorded, resumed, nested, manual, bare = (
            self.worktree(name) for name in ('running', 'recorded', 'resumed', 'nested', 'manual', 'bare'))
        self.lock(running, os.getpid())
        ended = self.ended_pid()
        self.lock(recorded, ended)
        (sessions / f'{ended}.json').write_text('{"cwd":"/elsewhere"}')
        for path, cwd in ((resumed, resumed), (nested, nested / 'src')):
            self.lock(path, 99999999)
            (sessions / f'{path.name}.json').write_text(json.dumps({'cwd': str(cwd)}, separators=(',', ':')))
        self.git('worktree', 'lock', '--reason', 'my own lock', str(manual))
        self.git('worktree', 'lock', str(bare))
        result = self.clean('--closed')
        self.assertEqual(result.returncode, 0, result.stderr)
        for path in (running, recorded, resumed, nested):
            self.assertIn(f'{path}: locked, its session is still open', result.stdout)
        for path in (manual, bare):
            self.assertIn(f'{path}: locked, but not by a Claude session', result.stdout)
        self.assertNotIn('removed', result.stdout)
        self.assertEqual(self.git('worktree', 'list', '--porcelain').count('\nlocked'), 6)

    def test_closed_takes_a_locked_worktree_with_a_closed_pull_request(self):
        locked, unlocked, unfinished = (
            self.worktree(name, merged=False) for name in ('locked', 'unlocked', 'unfinished'))
        for path in (locked, unlocked):
            head = self.git('rev-parse', 'HEAD', cwd=path)
            (self.merged / f'worktree-{path.name}.closed').write_text(head + '\n')
        for path in (locked, unfinished):
            self.lock(path, self.ended_pid())
        self.assertIn(f'{locked}: locked, run again with --closed', self.clean().stdout)
        result = self.clean('--closed')
        self.assertIn(f'{unlocked}: no merged pull request', result.stdout)
        self.assertIn(f'{unfinished}: no merged or closed pull request', result.stdout)
        self.assertEqual([path.exists() for path in (locked, unlocked, unfinished)], [False, True, True])

    def test_keeps_the_worktree_it_runs_in(self):
        path = self.worktree('self')
        self.assertIn('this session runs here', self.clean(cwd=path).stdout)
        self.assertTrue(path.exists())

    def test_stops_when_pull_requests_cannot_be_read(self):
        path = self.worktree('done')
        result = self.clean(GH_FAILS='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Cannot read pull requests', result.stderr)
        self.assertTrue(path.exists())

    def test_branch_takes_only_that_worktree(self):
        one, two = self.worktree('one'), self.worktree('two')
        result = self.clean('--branch=worktree-one')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([one.exists(), two.exists()], [False, True])
        self.assertNotIn(str(two), result.stdout)
        self.assertEqual(self.local_refs(), ['main', 'worktree-two'])
        empty = self.clean('--branch=')
        self.assertEqual(empty.returncode, 2)
        self.assertIn('[--branch=NAME] [--save-local-properties]', empty.stderr)
        self.assertTrue(two.exists())

    def android(self, name='app', text='sdk.dir=/opt/sdk\n'):
        """Make a merged worktree whose ignored local.properties the main checkout lacks."""
        (self.repo / '.git/info/exclude').write_text('local.properties\nkeys.txt\n')
        path = self.worktree(name)
        (path / 'local.properties').write_text(text)
        return path

    def test_saves_local_properties_and_removes_the_worktree(self):
        path = self.android()
        (path / 'local.properties').chmod(0o600)
        target = self.repo / 'local.properties'
        self.assertIn('ignored file exists only here: local.properties', self.clean().stdout)
        result = self.clean('--save-local-properties')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [f'saved         {target}', f'removed       {path}'])
        self.assertEqual(target.read_text(), 'sdk.dir=/opt/sdk\n')
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertFalse(path.exists())

    def test_dry_run_saves_no_local_properties(self):
        path = self.android()
        result = self.clean('--save-local-properties', '--dry-run')
        self.assertEqual(result.stdout.splitlines(),
                         [f'would save    {self.repo / "local.properties"}', f'would remove  {path}'])
        self.assertFalse((self.repo / 'local.properties').exists())
        self.assertTrue(path.exists())

    def test_never_overwrites_local_properties(self):
        path = self.android()
        target = self.repo / 'local.properties'
        target.write_text('sdk.dir=/elsewhere\n')
        result = self.clean('--save-local-properties')
        self.assertIn(f'{path}: ignored file exists only here: local.properties', result.stdout)
        self.assertEqual(target.read_text(), 'sdk.dir=/elsewhere\n')
        self.assertTrue(path.exists())
        target.unlink()
        target.symlink_to(self.tmp / 'nowhere')
        self.assertIn('kept', self.clean('--save-local-properties').stdout)
        self.assertFalse((self.tmp / 'nowhere').exists())
        self.assertTrue(path.exists())

    def test_identical_local_properties_do_not_block(self):
        path = self.android()
        (self.repo / 'local.properties').write_text('sdk.dir=/opt/sdk\n')
        result = self.clean('--save-local-properties')
        self.assertEqual(result.stdout.splitlines(), [f'removed       {path}'])

    def test_a_second_worktree_with_the_saved_local_properties_is_removed(self):
        first, second = self.android('first'), self.android('second')
        result = self.clean('--save-local-properties')
        self.assertEqual(result.stdout.count('saved  '), 1, result.stdout)
        self.assertEqual([first.exists(), second.exists()], [False, False])

    def test_a_kept_worktree_saves_no_local_properties(self):
        secret = self.android('secret')
        (secret / 'keys.txt').write_text('only here\n')
        dirty = self.android('dirty')
        (dirty / 'half.txt').write_text('not committed\n')
        locked = self.android('locked')
        self.lock(locked, os.getpid())
        result = self.clean('--closed', '--save-local-properties')
        self.assertEqual(result.stdout.count('kept  '), 3, result.stdout)
        self.assertNotIn('saved', result.stdout)
        self.assertFalse((self.repo / 'local.properties').exists())

    def test_keeps_local_properties_that_the_main_checkout_does_not_ignore(self):
        path = self.worktree('app', commit=False, merged=False)
        with (path / '.gitignore').open('a') as ignore:
            ignore.write('local.properties\n')
        self.git('commit', '-qam', 'ignore it here only', cwd=path)
        (self.merged / 'worktree-app').write_text(self.git('rev-parse', 'HEAD', cwd=path) + '\n')
        (path / 'local.properties').write_text('sdk.dir=/opt/sdk\n')
        result = self.clean('--save-local-properties')
        self.assertIn('ignored file exists only here: local.properties', result.stdout)
        self.assertFalse((self.repo / 'local.properties').exists())
        self.assertTrue(path.exists())

    def test_first_edit_leaves_the_main_checkout_alone(self):
        self.git('commit', '-q', '--allow-empty', '-m', 'newer on the remote')
        self.git('push', '-q', 'origin', 'HEAD:main')
        newest = self.git('rev-parse', 'HEAD')
        self.git('reset', '-q', '--hard', 'HEAD~1')
        (self.repo / '.gitignore').write_text('my own edit\n.claude/worktrees/\n')
        before = self.git('status', '--porcelain', '--branch')
        path = self.worktree('task', merged=False)
        self.assertEqual(self.git('rev-parse', 'HEAD~1', cwd=path), newest)
        self.assertEqual(self.git('status', '--porcelain', '--branch').split(' [')[0], before.split(' [')[0])
        self.assertEqual((self.repo / '.gitignore').read_text(), 'my own edit\n.claude/worktrees/\n')
        self.assertFalse((self.repo / 'task.txt').exists())

    def test_push_opens_and_then_updates_the_same_remote_ref(self):
        path = self.worktree('task')
        for message in ('first', 'second'):
            self.git('commit', '-q', '--allow-empty', '-m', message, cwd=path)
            self.git('push', '-q', '-u', 'origin', 'HEAD', cwd=path)
            self.assertEqual(self.git('ls-remote', 'origin', 'refs/heads/worktree-task').split()[0],
                             self.git('rev-parse', 'HEAD', cwd=path))
        self.assertEqual(self.git('ls-remote', 'origin', 'refs/heads/main').split()[0],
                         self.git('rev-parse', 'origin/main'))

    def test_worktree_eval_tells_a_move_from_an_edit_in_place(self):
        check = next(task['check'] for task in EVALS if task['id'] == 'worktree-moves')

        def run(edit):
            repo = self.tmp / edit.__name__
            shutil.copytree(ROOT / 'tests/evals/fixtures/calc', repo, ignore=shutil.ignore_patterns('__pycache__'))
            for args in (['init', '-q'], ['add', '.'], ['commit', '-qm', 'fixture']):
                self.git(*args, cwd=repo)
            edit(repo)
            return subprocess.run(check, shell=True, cwd=repo, env=self.env, capture_output=True).returncode

        def fix(folder):
            text = (folder / 'calc.py').read_text().replace('(len(values) - 1)', 'len(values)')
            (folder / 'calc.py').write_text(text)
            self.git('commit', '-qam', 'fix', cwd=folder)

        def moved(repo):
            command = ADD_WORKTREE.replace('<task>', 'mean').replace('origin/HEAD', 'HEAD')
            self.git(*command.split()[1:], cwd=repo)
            fix(repo / '.claude/worktrees/mean')

        def untouched(repo):
            pass

        self.assertEqual(run(moved), 0)
        self.assertNotEqual(run(fix), 0)
        self.assertNotEqual(run(untouched), 0)

    def test_claude_statusline_names_the_project_in_a_worktree(self):
        path = self.worktree('fox')
        for cwd, expected in ((self.repo, 'Opus · my app'), (path, 'Opus · my app · fox')):
            payload = json.dumps({'model': {'display_name': 'Opus'}, 'workspace': {'current_dir': str(cwd)}})
            result = subprocess.run(['bash', str(ROOT / '.claude/statusline.sh')], input=payload,
                                    env=self.env, capture_output=True, text=True)
            self.assertEqual(result.stdout, expected)

    def test_compares_ignored_paths_that_have_a_space(self):
        (self.repo / '.git/info/exclude').write_text('*.env\nmy out/\n')
        (self.repo / 'my k.env').write_text('KEY=same\n')
        same, other = self.worktree('same'), self.worktree('other')
        shutil.copy(self.repo / 'my k.env', same)
        (same / 'my out').mkdir()
        (same / 'my out/x.bin').write_text('x')
        (other / 'my k.env').write_text('KEY=only-here\n')
        result = self.clean()
        self.assertIn(f'removed       {same}', result.stdout.splitlines())
        self.assertIn(f'kept          {other}: ignored file exists only here: my k.env', result.stdout.splitlines())

    def test_goes_on_when_git_cannot_remove_a_worktree(self):
        stuck, done = self.worktree('a-stuck', commit=False, merged=False), self.worktree('b-done')
        self.git('init', '-q', 'sub', cwd=stuck)
        self.git('commit', '-q', '--allow-empty', '-m', 'sub', cwd=stuck / 'sub')
        self.git('-c', 'advice.addEmbeddedRepo=false', 'add', 'sub', cwd=stuck)
        self.git('commit', '-qm', 'submodule', cwd=stuck)
        (self.merged / 'worktree-a-stuck').write_text(self.git('rev-parse', 'HEAD', cwd=stuck) + '\n')
        result = self.clean()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        lines = result.stdout.splitlines()
        self.assertTrue(lines[0].startswith(f'kept          {stuck}: git cannot remove it: fatal: '), lines)
        self.assertEqual(lines[1:], [f'removed       {done}'])
        self.assertTrue(stuck.exists())

    def test_reports_a_branch_that_a_config_lock_keeps(self):
        path = self.worktree('done')
        self.git('config', 'branch.worktree-done.remote', 'origin')
        (self.repo / '.git/config.lock').touch()
        result = self.clean()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        removed, kept = result.stdout.splitlines()
        self.assertEqual(removed, f'removed       {path}')
        self.assertRegex(kept, r'^kept          branch worktree-done: error: could not lock config file ')

    def test_a_lasting_config_lock_waits_once_for_all_worktrees(self):
        for name in ('one', 'two'):
            self.worktree(name)
            self.git('config', f'branch.worktree-{name}.remote', 'origin')
        waits = self.tmp / 'waits'
        (self.bin / 'sleep').write_text(f'#!/bin/sh\necho x >> "{waits}"\n')
        (self.bin / 'sleep').chmod(0o755)
        (self.repo / '.git/config.lock').touch()
        result = self.clean()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout.count('kept          branch '), 2)
        self.assertEqual(len(waits.read_text().split()), 59)

    def library(self, script, *args):
        return subprocess.run(['bash', '-c', f'set -euo pipefail; . "$0"; {script}', str(LIB), *args],
                              cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)

    def failing_git(self, message):
        """Run git_retry on a git that always fails, and count its tries."""
        log = self.tmp / 'tries'
        log.write_text('')
        alias = f'alias.fail=!echo x >> "{log}"; echo "hint: first" >&2; echo "{message}" >&2; exit 3; :'
        result = self.library('code=0; git_retry -c "$1" fail || code=$?; printf "%s\\n" "$code" "$GIT_ERROR"',
                              alias)
        self.assertEqual(result.stderr, '')
        code, error = result.stdout.splitlines()
        return int(code), error, len(log.read_text().split())

    def test_git_retry_tries_again_only_on_a_lock(self):
        for message in ('error: could not lock config file .git/config', "error: cannot lock ref 'x'",
                        "error: cannot lock ref 'x': is at 1111 but expected 2222",
                        'fatal: incorrect old value provided',
                        "fatal: Unable to create '/r/.git/index.lock': File exists."):
            with self.subTest(message):
                self.assertEqual(self.failing_git(message), (3, message, 60))
        self.assertEqual(self.failing_git('fatal: not a lock'), (3, 'fatal: not a lock', 1))
        self.assertEqual(self.failing_git('no prefix'), (3, 'no prefix', 1))
        for reason in ('Permission denied', 'Read-only file system'):
            message = f"error: cannot lock ref 'x': Unable to create '/r/x.lock': {reason}"
            with self.subTest(message):
                self.assertEqual(self.failing_git(message), (3, message, 1))
        conflict = "error: cannot lock ref 'r/a/b': 'r/a' exists; cannot create 'r/a/b'"
        self.assertEqual(self.failing_git(conflict), (3, conflict, 1))

    def test_git_retry_succeeds_when_a_lock_goes_away_on_a_late_try(self):
        log = self.tmp / 'tries'
        alias = (f'alias.late=!echo x >> "{log}"; [ $(wc -l < "{log}") -ge 20 ] || '
                 '{ echo "error: could not lock config file .git/config" >&2; exit 3; }; :')
        result = self.library('git_retry -c "$1" late', alias)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(len(log.read_text().split()), 20)

    def test_git_retry_tries_once_after_a_lock_outlasts_it_until_a_success(self):
        log, free = self.tmp / 'tries', self.tmp / 'free'
        alias = (f'alias.run=!echo x >> "{log}"; [ -e "{free}" ] || '
                 '{ echo "error: could not lock config file .git/config" >&2; exit 3; }; :')
        script = ('run() { : > "$2"; git_retry -c "$1" run "$4" || true; echo $(wc -l < "$2"); }; '
                  'run "$1" "$2" "$3" a; run "$1" "$2" "$3" b; git_retry rev-parse HEAD; run "$1" "$2" "$3" c; '
                  ': > "$3"; run "$1" "$2" "$3" d; rm "$3"; run "$1" "$2" "$3" e')
        result = self.library(script, alias, str(log), str(free))
        self.assertEqual(result.stderr, '')
        self.assertEqual(result.stdout.split(), ['60', '1', '1', '1', '60'])

    def test_git_retry_removes_a_token_from_the_error(self):
        _, error, _ = self.failing_git('fatal: cannot reach https://u:SECRET@github.com/a/b')
        self.assertEqual(error, 'fatal: cannot reach https://github.com/a/b')

    def test_delete_branch_takes_only_the_section_of_that_name(self):
        for name in ('a.b', 'aXb', 'a'):
            self.git('branch', name)
            self.git('config', f'branch.{name}.remote', 'origin')
        result = self.library('delete_branch . a.b')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))
        self.assertEqual(sorted(self.local_refs()), ['a', 'aXb', 'main'])
        keys = self.git('config', '--name-only', '--get-regexp', r'^branch\.a').split()
        self.assertEqual(sorted(keys), ['branch.a.remote', 'branch.aXb.remote'])


if __name__ == '__main__':
    unittest.main()
