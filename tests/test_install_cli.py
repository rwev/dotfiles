"""Cover the installer's flags, log, and failure handling in isolated homes."""
import os
from pathlib import Path
import pty
import stat
import subprocess
import tempfile
import unittest
import shutil

ROOT = Path(__file__).resolve().parents[1]
HELP_POINTER = 'Run bash install.sh --help for options.\n'
LOADER = 'source "$HOME/.zshrc.core"'


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="installer-cli-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home with ' quotes $ and `ticks`"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in {
            'CLAUDE_CONFIG_DIR', 'COPILOT_HOME', 'XDG_CONFIG_HOME',
            'GROK_HOME', 'XDG_DATA_HOME', 'NO_COLOR'}}
        self.env['HOME'] = str(self.home)
        self.env['TERM'] = 'xterm-256color'

    def run_installer(self, *args, code=0):
        result = subprocess.run(['/bin/bash', str(ROOT / 'install.sh'), *args],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def commands(self, *names, **stubs):
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for name in names:
            (directory / name).symlink_to(shutil.which(name))
        for name, body in stubs.items():
            stub = directory / name
            stub.write_text('#!/bin/sh\n' + body + '\n')
            stub.chmod(0o755)
        return str(directory)

    def assert_usage_error(self, args, message):
        result = self.run_installer(*args, code=2)
        self.assertEqual(result.stderr, f'[error] {message}\n' + HELP_POINTER)
        self.assertEqual(result.stdout, '')
        self.assertEqual(list(self.home.iterdir()), [])

    def test_old_names_name_the_new_ones(self):
        for args, message in [
            (('--tools=claude',), '--tools is now --harnesses'),
            (('--tools', 'claude'), '--tools is now --harnesses'),
            (('--everything',), '--everything is now --all'),
            (('--pretty',), '--pretty is now --viewers'),
            (('--shell',), '--shell is now --login-shell'),
            (('--git',), '--git is now --gitconfig'),
            (('--agents-only',), '--agents-only is now --agents'),
            (('--harnesses=universal',), 'universal is now none'),
            (('--agents', '--harnesses', 'universal'), 'universal is now none'),
        ]:
            with self.subTest(args=args):
                self.assert_usage_error(args, message)

    def test_typos_get_a_suggestion(self):
        for arg, hint in [
            ('--dryrun', '--dry-run'),
            ('--zsrhc', '--zshrc'),
            ('--harness=grok', '--harnesses'),
            ('--verbos', '--verbose'),
            ('antidote', '--antidote'),
        ]:
            with self.subTest(arg=arg):
                self.assert_usage_error((arg,), f'Unknown argument: {arg}. Did you mean {hint}?')
        for arg in ['--bogus', '-x']:
            with self.subTest(arg=arg):
                self.assert_usage_error((arg,), f'Unknown argument: {arg}')

    def test_bad_harness_lists(self):
        for args, message in [
            (('--harnesses=bad',), 'Unknown harness: bad (valid: claude, copilot, grok, none)'),
            (('--harnesses=claude,,grok',), 'Invalid harness list: claude,,grok'),
            (('--harnesses=,grok',), 'Invalid harness list: ,grok'),
            (('--harnesses=none,grok',), 'none must be used alone'),
            (('--harnesses=',), '--harnesses requires a value'),
            (('--harnesses',), '--harnesses requires a value'),
            (('--harnesses', '-n'), '--harnesses requires a value'),
            (('--zshrc', '--harnesses', 'grok'), '--harnesses requires the agents module'),
            (('--all', '--zshrc'), '--all cannot be combined with module flags'),
        ]:
            with self.subTest(args=args):
                self.assert_usage_error(args, message)

    def test_harnesses_take_a_separate_value_with_spaces_and_duplicates(self):
        output = self.run_installer('-n', '--agents', '--harnesses', 'grok, claude,  grok').stdout
        self.assertIn('\nWould install harnesses: claude, grok\n', output)
        self.assertIn('To apply: bash install.sh --agents --harnesses=grok,claude\n', output)
        self.assertEqual(list(self.home.iterdir()), [])
        self.run_installer('--agents', '--harnesses', 'grok')
        self.assertTrue((self.home / '.grok/AGENTS.md').is_file())
        self.assertFalse((self.home / '.claude').exists())

    def test_short_preview_flag_prints_the_whole_log(self):
        result = self.run_installer('-n', '--gitconfig')
        self.assertEqual(result.stdout, (
            'Dotfiles installer (preview: nothing will change)\n'
            '\n'
            'gitconfig\n'
            '  would link    ~/.gitconfig\n'
            '\n'
            'Would install modules: gitconfig\n'
            '1 change, 0 unchanged, 0 backups, 0 warnings\n'
            'Dry run complete. Nothing changed. To apply: bash install.sh --gitconfig\n'))
        self.assertEqual(result.stderr, '')
        self.assertEqual(list(self.home.iterdir()), [])

    def test_summary_repeats_backups(self):
        (self.home / '.gitconfig').write_text('mine\n')
        line = '  backed up     ~/.gitconfig → ~/.gitconfig.bak\n'
        self.assertEqual(self.run_installer('--gitconfig').stdout, (
            'Dotfiles installer\n'
            '\n'
            'gitconfig\n'
            + line +
            '  linked        ~/.gitconfig\n'
            '\n'
            'Installed modules: gitconfig\n'
            '1 change, 0 unchanged, 1 backup, 0 warnings\n'
            + line +
            'Done.\n'))
        self.assertEqual((self.home / '.gitconfig.bak').read_text(), 'mine\n')

    def test_second_run_shows_only_a_count_without_verbose(self):
        self.run_installer('--zshrc')
        self.assertEqual(self.run_installer('--zshrc').stdout, (
            'Dotfiles installer\n'
            '\n'
            'zshrc\n'
            '  3 unchanged\n'
            '\n'
            'Installed modules: zshrc\n'
            '0 changes, 3 unchanged, 0 backups, 0 warnings\n'
            'Done.\n'))
        for flag in ['-v', '--verbose']:
            with self.subTest(flag=flag):
                output = self.run_installer('--zshrc', flag).stdout
                for path in ['~/.zshrc.core', '~/.zsh_plugins.txt', '~/.zshrc']:
                    self.assertIn(f'\n  unchanged     {path}\n', output)

    def test_commands_print_only_with_verbose(self):
        command = f'  $ ln -s {ROOT}/.gitconfig {self.home}/.gitconfig\n'
        self.assertNotIn('  $ ', self.run_installer('-n', '--gitconfig').stdout)
        self.assertIn(command, self.run_installer('-n', '-v', '--gitconfig').stdout)

    def test_no_color_in_a_pipe(self):
        self.env['PATH'] = self.commands('basename', 'dirname')
        preview = self.run_installer('-n', '--antidote')
        failure = self.run_installer('--antidote', code=1)
        self.assertIn('[warn]  ', preview.stdout)
        self.assertIn('[error] ', failure.stderr)
        self.assertNotIn('\x1b', preview.stdout + preview.stderr + failure.stdout + failure.stderr)

    def run_in_terminal(self, *args):
        leader, follower = pty.openpty()
        process = subprocess.Popen(['/bin/bash', str(ROOT / 'install.sh'), *args], env=self.env,
                                   stdin=subprocess.DEVNULL, stdout=follower, stderr=follower)
        os.close(follower)
        output = b''
        while True:
            try:
                chunk = os.read(leader, 4096)
            except OSError:  # Linux reports the closed terminal as an error.
                break
            if not chunk:
                break
            output += chunk
        os.close(leader)
        process.wait(timeout=30)
        return output.decode()

    def test_color_on_a_terminal_unless_disabled(self):
        self.env['PATH'] = self.commands('basename', 'dirname')
        for override, warning, failure in [
            ({}, '\x1b[1;33m[warn]\x1b[0m  git is missing', '\x1b[1;31m[error]\x1b[0m git is required'),
            ({'NO_COLOR': '1'}, '[warn]  git is missing', '[error] git is required'),
            ({'TERM': 'dumb'}, '[warn]  git is missing', '[error] git is required'),
        ]:
            with self.subTest(override=override):
                original = dict(self.env)
                self.env.update(override)
                preview = self.run_in_terminal('-n', '--antidote')
                stopped = self.run_in_terminal('--antidote')
                self.env = original
                self.assertIn(warning, preview)
                self.assertIn(failure, stopped)
                if override:
                    self.assertNotIn('\x1b', preview + stopped)

    def test_symlinked_home_and_parent_of_home(self):
        real = Path(self.tmp.name) / 'real'
        (real / 'home').mkdir(parents=True)
        parent = Path(self.tmp.name) / 'parent'
        parent.symlink_to(real)
        home = Path(self.tmp.name) / 'linked-home'
        home.symlink_to(real / 'home')
        for value in [str(parent / 'home'), str(home), f'{home}//']:
            with self.subTest(home=value):
                shutil.rmtree(real / 'home')
                (real / 'home').mkdir()
                self.env['HOME'] = value
                self.run_installer('--zshrc', '--agents')
                self.assertTrue((real / 'home/.claude/CLAUDE.md').is_file())
                self.assertTrue((real / 'home/.zshrc.core').is_symlink())

    def test_configured_directory_outside_home(self):
        real = Path(self.tmp.name) / 'real'
        real.mkdir()
        parent = Path(self.tmp.name) / 'parent'
        parent.symlink_to(real)
        self.env['CLAUDE_CONFIG_DIR'] = str(parent / 'claude')
        self.run_installer('--agents', '--harnesses=claude')
        self.assertTrue((real / 'claude/CLAUDE.md').is_file())
        outside = Path(self.tmp.name) / 'outside'
        outside.mkdir()
        link = Path(self.tmp.name) / 'claude-link'
        link.symlink_to(outside)
        for value in [str(link), f'{link}/', f'{link}//']:
            with self.subTest(value=value):
                self.env['CLAUDE_CONFIG_DIR'] = value
                result = self.run_installer('--agents', '--harnesses=claude', code=1)
                self.assertIn('Refusing to write through directory symlink', result.stderr)
                self.assertEqual(list(outside.iterdir()), [])

    def test_preview_reports_an_unmanaged_directory_link(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (self.home / '.config').symlink_to(outside)
        self.env['COPILOT_HOME'] = str(self.home / '.config/copilot')
        result = self.run_installer('-n', '--agents', '--harnesses=copilot', code=1)
        self.assertIn('Refusing to write through directory symlink: ~/.config\n', result.stderr)
        self.assertNotIn('unbound variable', result.stderr)

    def test_failure_names_the_modules_and_the_resume_command(self):
        stubs = self.commands(zsh='exit 0', sudo='exit 0', chsh='exit 1')
        self.env['PATH'] = stubs + os.pathsep + os.environ['PATH']
        self.env['SHELL'] = '/bin/bash'
        result = self.run_installer('--gitconfig', '--login-shell', '--antidote', code=1)
        self.assertEqual(result.stderr, (
            '[error] Module login-shell failed.\n'
            '        Completed: gitconfig\n'
            '        Not run:   antidote\n'
            '        Resume:    bash install.sh --login-shell --antidote\n'))
        self.assertNotIn('Done.', result.stdout)
        self.assertTrue((self.home / '.gitconfig').is_symlink())

    def test_failing_git_clone_exits_one(self):
        self.env['PATH'] = self.commands(git='exit 42') + os.pathsep + os.environ['PATH']
        result = self.run_installer('--zshrc', '--antidote', code=1)
        self.assertEqual(result.stderr, (
            '[error] Module antidote failed.\n'
            '        Completed: zshrc\n'
            '        Not run:   none\n'
            '        Resume:    bash install.sh --antidote\n'))

    def test_preview_failure_resumes_as_a_preview(self):
        self.env['PATH'] = self.commands('basename', 'dirname')
        result = self.run_installer('-n', '--packages', code=1)
        self.assertIn('No supported package manager found.', result.stderr)
        self.assertIn('        Resume:    bash install.sh --packages --dry-run\n', result.stderr)

    def test_failed_backup_is_reported_to_a_caller_that_tests_the_status(self):
        self.env['PATH'] = self.commands(mv='exit 1') + os.pathsep + os.environ['PATH']
        dest = self.home / 'mine'
        dest.write_text('mine\n')
        for call in ['backup_file "$2"', 'link_file "$DOTFILES_DIR/.gitconfig" "$2"']:
            with self.subTest(call=call):
                result = subprocess.run(
                    ['/bin/bash', '-c',
                     f'source "$1" --gitconfig; {call} || echo "failed ${{#BACKUPS[@]}} $CHANGES $MODULE_CHANGES"',
                     'bash', str(ROOT / 'install.sh'), str(dest)],
                    env=self.env, capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stdout), (0, 'failed 0 0 0\n'), result.stderr)
                self.assertEqual(dest.read_text(), 'mine\n')
                self.assertEqual([p.name for p in self.home.iterdir()], ['mine'])

    def test_missing_requirement_stops_before_any_write(self):
        self.env['PATH'] = self.commands('basename', 'dirname')
        for flag, message in [
            ('--agents', 'jq is required for agent installation'),
            ('--antidote', 'git is required for the antidote module'),
            ('--login-shell', 'zsh is required for the login-shell module'),
        ]:
            with self.subTest(flag=flag):
                result = self.run_installer('--zshrc', '--gitconfig', flag, code=1)
                self.assertEqual(result.stderr, f'[error] {message}\n')
                self.assertEqual(list(self.home.iterdir()), [])

    def test_preview_warns_about_a_missing_requirement(self):
        self.env['PATH'] = self.commands('basename', 'dirname')
        for flag, warning in [
            ('--antidote', '[warn]  git is missing. A real run needs it for the antidote module; '
                           '--packages installs it.'),
            ('--login-shell', '[warn]  zsh is missing. A real run needs it for the login-shell module; '
                              '--packages installs it.'),
        ]:
            with self.subTest(flag=flag):
                output = self.run_installer('-n', flag).stdout
                self.assertEqual(output.splitlines().count(warning), 2)
                self.assertIn(', 1 warning\n', output)

    def test_installed_antidote_needs_no_git(self):
        (self.home / '.local/share/antidote').mkdir(parents=True)
        self.env['PATH'] = self.commands('basename', 'dirname')
        output = self.run_installer('--antidote').stdout
        self.assertIn('0 changes, 1 unchanged, 0 backups, 0 warnings\n', output)

    def test_zshrc_keeps_its_mode(self):
        zshrc = self.home / '.zshrc'
        for mode in [0o640, 0o444]:
            with self.subTest(mode=oct(mode)):
                if zshrc.exists():
                    zshrc.unlink()
                zshrc.write_text('export LOCAL=1\n')
                zshrc.chmod(mode)
                output = self.run_installer('--zshrc').stdout
                self.assertEqual(zshrc.read_text(), LOADER + '\n\nexport LOCAL=1\n')
                self.assertEqual(stat.S_IMODE(zshrc.stat().st_mode), mode)
                self.assertIn('\n  added         ~/.zshrc (loader line)\n', output)
                self.assertEqual(list(self.home.glob('.zshrc.tmp.*')), [])

    def test_commented_loader_line_does_not_count(self):
        zshrc = self.home / '.zshrc'
        zshrc.write_text('  # ' + LOADER + '\n')
        self.run_installer('--zshrc')
        self.assertEqual(zshrc.read_text(), LOADER + '\n\n  # ' + LOADER + '\n')

    def test_preview_replaces_a_symlinked_zshrc(self):
        target = self.home / 'own.zshrc'
        target.write_text(LOADER + '\n')
        (self.home / '.zshrc').symlink_to(target)
        output = self.run_installer('-n', '--zshrc').stdout
        self.assertIn('\n  would back up ~/.zshrc → ~/.zshrc.bak\n', output)
        self.assertIn('\n  would create  ~/.zshrc (loader line)\n', output)
        self.assertTrue((self.home / '.zshrc').is_symlink())

    def test_unset_shell_does_not_stop_the_login_shell_module(self):
        self.env['PATH'] = self.commands(zsh='exit 0') + os.pathsep + os.environ['PATH']
        result = subprocess.run(
            ['/bin/bash', '-c', 'source "$1" -n --login-shell; unset SHELL; main',
             'bash', str(ROOT / 'install.sh')], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('\n  would update  default shell (', result.stdout)


if __name__ == '__main__':
    unittest.main()
