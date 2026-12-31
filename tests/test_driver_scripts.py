"""Check the platform guard and the syntax of the driver scripts."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Resolved here, because one test gives the script a PATH with no bash.
BASH = shutil.which('bash')
# The arguments are valid, so only the guard stops a run before it writes.
SCRIPTS = {
    'claude-issue-runner.sh': ['--repo', 'acme/widget', '--issue', '7'],
}


class DriverScriptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='driver-scripts-')
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.sessions = self.path / 'sessions'
        self.sessions.mkdir()
        self.empty = self.path / 'empty'
        self.empty.mkdir()
        # Bash keeps an inherited OSTYPE, so the guard fires on a supported system too.
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.path), 'OSTYPE': 'freebsd14',
                    'CLAUDE_SESSIONS_DIR': str(self.sessions), 'CLAUDE_WORKSPACE_DIR': str(self.path / 'work')}

    def bash(self, *args):
        return subprocess.run([BASH, *args], env=self.env, cwd=self.path,
                              capture_output=True, text=True, timeout=30)

    def assert_refused(self, name, args, message):
        result = self.bash(str(ROOT / '.claude' / name), *args)
        self.assertEqual((result.returncode, result.stdout), (1, ''), result.stderr)
        self.assertRegex(result.stderr, rf'\A{message}\n\Z')
        self.assertEqual(sorted(self.path.rglob('*')), [self.empty, self.sessions])

    def test_another_system_is_named_before_anything_is_written(self):
        for path in [os.environ['PATH'], str(self.empty)]:
            self.env['PATH'] = path
            for name, args in SCRIPTS.items():
                with self.subTest(name, path=path):
                    self.assert_refused(name, args, rf'{name} runs only on Linux and macOS, not on freebsd14')

    def test_a_missing_lock_command_is_named_before_anything_is_written(self):
        self.env['PATH'] = str(self.empty)
        for system, command in [('linux-gnu', 'flock'), ('darwin25', 'lockf')]:
            self.env['OSTYPE'] = system
            for name, args in SCRIPTS.items():
                with self.subTest(name, system=system):
                    self.assert_refused(name, args, rf'{name} needs {command}, which is not on PATH')

    def test_help_works_on_another_system(self):
        for name in SCRIPTS:
            with self.subTest(name):
                result = self.bash(str(ROOT / '.claude' / name), '--help')
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                self.assertIn('Usage:', result.stdout)

    def test_each_script_parses(self):
        for name in SCRIPTS:
            with self.subTest(name):
                result = self.bash('-n', str(ROOT / '.claude' / name))
                self.assertEqual((result.returncode, result.stderr), (0, ''))


if __name__ == '__main__':
    unittest.main()
