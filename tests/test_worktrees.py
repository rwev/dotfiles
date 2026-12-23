"""Exercise the agent launchers and the worktree cleanup in throwaway repos."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / '.agents/skills/my-worktrees/clean.sh'
FAKE_GH = '''#!/usr/bin/env bash
[[ -z "${GH_FAILS:-}" ]] || exit 1
while [[ "$1" != --head ]]; do shift; done
cat "$MERGED/${2//\\//_}" 2>/dev/null || true
'''
FAKE_AGENT = '#!/usr/bin/env bash\nprintf "%s\\n" "${0##*/}" "$@"\n'


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='worktrees-')
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.bin, self.merged = self.tmp / 'bin', self.tmp / 'merged'
        self.bin.mkdir()
        self.merged.mkdir()
        for name, text in (('gh', FAKE_GH), ('claude', FAKE_AGENT), ('grok', FAKE_AGENT)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.env = {
            'PATH': f'{self.bin}:{os.environ["PATH"]}', 'HOME': str(self.tmp), 'MERGED': str(self.merged),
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

    def worktree(self, name, commit=True, merged=True):
        """Start a worktree as Claude does, then move it to a feature branch as the rules say."""
        path = self.repo / '.claude/worktrees' / name
        self.git('worktree', 'add', '-q', '-b', f'worktree-{name}', str(path), 'origin/main')
        self.git('switch', '-q', '-c', f'feat/{name}', cwd=path)
        if commit:
            (path / f'{name}.txt').write_text('work\n')
            self.git('add', '.', cwd=path)
            self.git('commit', '-qm', name, cwd=path)
        if merged:
            (self.merged / f'feat_{name}').write_text(self.git('rev-parse', 'HEAD', cwd=path) + '\n')
        return path

    def clean(self, *args, cwd=None, **env):
        return subprocess.run(['bash', str(CLEAN), *args], cwd=cwd or self.repo, env={**self.env, **env},
                              capture_output=True, text=True)

    def branches(self):
        return self.git('branch', '--format=%(refname:short)').split()

    def test_removes_a_merged_worktree_and_both_branches(self):
        path = self.worktree('done')
        preview = self.clean('--dry-run')
        self.assertIn('would remove', preview.stdout)
        self.assertTrue(path.exists())
        result = self.clean()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(path.exists())
        self.assertEqual(self.branches(), ['main'])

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
        before = self.branches()
        result = self.clean('--closed')
        self.assertEqual(result.returncode, 0, result.stderr)
        for reason in ('uncommitted files', 'ignored file exists only here: .env', 'no branch',
                       'no merged pull request for its last commit'):
            self.assertIn(reason, result.stdout)
        self.assertNotIn('removed', result.stdout)
        self.assertEqual(self.branches(), before)
        self.assertEqual((dirty / 'half.txt').read_text(), 'not committed\n')

    def test_copied_ignored_files_and_build_output_do_not_block(self):
        (self.repo / '.env').write_text('KEY=same\n')
        path = self.worktree('copied')
        shutil.copy(self.repo / '.env', path)
        (path / 'build').mkdir()
        (path / 'build/out.bin').write_text('x')
        self.assertIn('removed', self.clean().stdout)
        self.assertFalse(path.exists())

    def test_locked_worktree_needs_closed(self):
        path = self.worktree('locked')
        self.git('worktree', 'lock', '--reason', 'claude session locked (pid 1)', str(path))
        self.assertIn('locked, its session can still be open', self.clean().stdout)
        self.assertTrue(path.exists())
        self.assertIn('removed', self.clean('--closed').stdout)
        self.assertFalse(path.exists())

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

    @unittest.skipUnless(shutil.which('zsh'), 'zsh is not installed')
    def test_launchers_start_a_worktree_only_in_a_main_checkout(self):
        lines = (ROOT / '.zshrc').read_text().splitlines()
        rc = self.tmp / 'zshrc'
        rc.write_text('\n'.join(lines[lines.index('# Agents share the main checkout, so a session that starts '
                                             'there gets its own worktree.'):]))

        def launch(command, cwd):
            # A reload meets the aliases that an older .zshrc set.
            script = f'alias cld=old grk=old\nsource {rc}\neval {shlex.quote(command)}'
            result = subprocess.run(['zsh', '-f', '-c', script], cwd=cwd, text=True,
                                    env=self.env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout.splitlines()

        worktree = self.worktree('here')
        plain = self.tmp / 'plain'
        plain.mkdir()
        claude, grok = ['claude', '--dangerously-skip-permissions'], ['grok', '--always-approve']
        self.assertEqual(launch("cld 'fix it'", self.repo),
                         ['claude', '--worktree', '--dangerously-skip-permissions', 'fix it'])
        self.assertEqual(launch("grk 'fix it'", self.repo),
                         ['grok', '--worktree', '--worktree-ref', 'origin/HEAD', '--always-approve', 'fix it'])
        for cwd in (worktree, plain):
            self.assertEqual(launch('cld', cwd), claude)
            self.assertEqual(launch('grk', cwd), grok)
        here = 'Work in this checkout. Do not make a worktree.'
        self.assertEqual(launch('cldh', self.repo),
                         ['claude', '--append-system-prompt', here, '--dangerously-skip-permissions'])
        self.assertEqual(launch('grkh', self.repo), ['grok', '--rules', here, '--always-approve'])
        self.git('remote', 'remove', 'origin')
        self.assertEqual(launch('grk', self.repo), ['grok', '--worktree', '--always-approve'])

    def test_claude_statusline_names_the_project_in_a_worktree(self):
        path = self.worktree('fox')
        for cwd, expected in ((self.repo, 'Opus · my app · main'), (path, 'Opus · my app · feat/fox')):
            payload = json.dumps({'model': {'display_name': 'Opus'}, 'workspace': {'current_dir': str(cwd)}})
            result = subprocess.run(['bash', str(ROOT / '.claude/statusline.sh')], input=payload,
                                    env=self.env, capture_output=True, text=True)
            self.assertEqual(result.stdout, expected)


if __name__ == '__main__':
    unittest.main()
