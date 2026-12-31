"""Exercise the worktree command from the rules in throwaway repos."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADD_WORKTREE = re.search(r'^  (git worktree add .*)$', (ROOT / '.agents/AGENTS.md').read_text(), re.M).group(1)
EVALS = json.loads((ROOT / 'tests/evals/tasks.json').read_text())


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='worktrees-')
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {
            'PATH': os.environ['PATH'], 'HOME': str(self.tmp),
            'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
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

    def worktree(self, name, commit=True):
        """Make a worktree with the command that the rules give."""
        path = self.repo / '.claude/worktrees' / name
        subprocess.run(ADD_WORKTREE.replace('<task>', name), shell=True, cwd=self.repo, env=self.env,
                       check=True, capture_output=True)
        if commit:
            (path / f'{name}.txt').write_text('work\n')
            self.git('add', '.', cwd=path)
            self.git('commit', '-qm', name, cwd=path)
        return path

    def test_first_edit_leaves_the_main_checkout_alone(self):
        self.git('commit', '-q', '--allow-empty', '-m', 'newer on the remote')
        self.git('push', '-q', 'origin', 'HEAD:main')
        newest = self.git('rev-parse', 'HEAD')
        self.git('reset', '-q', '--hard', 'HEAD~1')
        (self.repo / '.gitignore').write_text('my own edit\n.claude/worktrees/\n')
        before = self.git('status', '--porcelain', '--branch')
        path = self.worktree('task')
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


if __name__ == '__main__':
    unittest.main()
