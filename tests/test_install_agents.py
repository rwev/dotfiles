"""Check what the agents module reports and changes, in isolated homes."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ALL_HARNESSES = '--harnesses=claude,opencode,copilot,grok'
VERBS = {'would link': 'linked', 'would create': 'created', 'would update': 'updated',
         'would remove': 'removed', 'would add': 'added', 'would back up': 'backed up'}
LINE = re.compile(r'^  (%s) +(.+)$' % '|'.join([*VERBS, *VERBS.values()]), re.MULTILINE)


def reported(output):
    """Return the (real verb, path) pairs that a run lists."""
    changes = set()
    for verb, rest in LINE.findall(output):
        verb = VERBS.get(verb, verb)
        path = rest.split(' → ')[1] if verb == 'backed up' else rest.split(' (')[0]
        changes.add((verb, path))
    return changes


class AgentInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agents-module-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home with ' quotes $ and `ticks`"
        self.home.mkdir()
        self.scratch = Path(self.tmp.name) / 'scratch'
        self.scratch.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in {
            'CLAUDE_CONFIG_DIR', 'COPILOT_HOME', 'XDG_CONFIG_HOME',
            'GROK_HOME', 'XDG_DATA_HOME'}}
        self.env['HOME'] = str(self.home)
        self.env['TMPDIR'] = str(self.scratch)

    def install(self, *args):
        result = subprocess.run(['/bin/bash', str(ROOT / 'install.sh'), '--agents', *args],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(list(self.scratch.iterdir()), [])
        return result.stdout

    def snapshot(self):
        return {str(p.relative_to(self.home)): ('link', os.readlink(p)) if p.is_symlink()
                else ('dir',) if p.is_dir() else ('file', p.read_bytes())
                for p in self.home.rglob('*')}

    def preview_then_install(self, *args):
        before = self.snapshot()
        preview = self.install('--dry-run', *args)
        self.assertEqual(self.snapshot(), before)
        real = self.install(*args)
        after = self.snapshot()
        self.assertEqual(reported(preview), reported(real))
        touched = {'~/' + path for path in before.keys() | after.keys()
                   if before.get(path) != after.get(path)
                   and (before.get(path) or after.get(path)) != ('dir',)}
        self.assertEqual({path for _, path in reported(real)}, touched)
        return preview, real

    def test_fresh_preview_names_what_the_install_changes(self):
        preview, _ = self.preview_then_install(ALL_HARNESSES)
        for path in ['~/.claude/settings.json', '~/.claude/settings.local.json',
                     '~/.claude/CLAUDE.md', '~/.agents/exports/default.md',
                     '~/.grok/config.toml']:
            self.assertIn(('created', path), reported(preview))

    def test_fresh_install_makes_no_backup(self):
        output = self.install(ALL_HARNESSES)
        self.assertEqual(list(self.home.rglob('*.bak*')), [])
        self.assertNotIn('backed up', output)
        for path in ['.claude/settings.local.json', '.config/opencode/opencode.local.json']:
            self.assertEqual((self.home / path).read_text(), '{}\n')

    def test_second_run_reports_no_changes(self):
        self.install(ALL_HARNESSES)
        before = self.snapshot()
        for args in ((ALL_HARNESSES, '--dry-run'), (ALL_HARNESSES,)):
            with self.subTest(args=args):
                output = self.install(*args)
                self.assertEqual(reported(output), set())
                self.assertRegex(output, r'(?m)^0 changes, \d+ unchanged, 0 backups, 0 warnings$')
                self.assertEqual(self.snapshot(), before)

    def test_preview_of_a_changed_home_names_what_the_install_changes(self):
        self.install(ALL_HARNESSES)
        claude = self.home / '.claude'
        (claude / 'claude-issue-runner.sh').unlink()
        (claude / 'CLAUDE.md').write_text('my own rules\n')
        live = claude / 'settings.json'
        live.write_text(json.dumps({**json.loads(live.read_text()), 'model': 'sonnet'}))
        export = self.home / '.agents/exports/default.md'
        export.write_text(export.read_text() + 'stale\n')
        skill = self.home / '.agents/skills/my-test'
        skill.unlink()
        skill.symlink_to(ROOT / '.claude/skills/my-test')
        (self.home / '.agents/skills/my-gone').symlink_to(ROOT / '.agents/skills/my-gone')
        (self.home / '.grok/config.toml').write_text('[ui]\ntheme = "local"\n')
        (self.home / '.config/git/ignore').write_text('*.local\n')

        preview, real = self.preview_then_install(ALL_HARNESSES)
        self.assertEqual(reported(preview), {
            ('linked', '~/.claude/claude-issue-runner.sh'),
            ('backed up', '~/.claude/CLAUDE.md.bak'),
            ('updated', '~/.claude/CLAUDE.md'),
            ('created', '~/.claude/CLAUDE.local.md'),
            ('updated', '~/.claude/settings.local.json'),
            ('backed up', '~/.claude/settings.json.bak'),
            ('updated', '~/.claude/settings.json'),
            ('updated', '~/.claude/settings.generated.json'),
            ('updated', '~/.agents/exports/default.md'),
            ('backed up', '~/.agents/backups/skills/my-test.bak'),
            ('linked', '~/.agents/skills/my-test'),
            ('removed', '~/.agents/skills/my-gone'),
            ('added', '~/.grok/config.toml'),
            ('added', '~/.config/git/ignore'),
        })
        for output in (preview, real):
            self.assertIn('Keeping settings changed in the app, now in ~/.claude/settings.local.json: model\n',
                          output)
        self.assertIn('my own rules', (claude / 'CLAUDE.local.md').read_text())
        self.assertIn('my own rules', (claude / 'CLAUDE.md').read_text())

    def test_stale_checkout_links_are_pruned_and_other_links_stay(self):
        stale = ['.agents/skills/my-gone', '.agents/agents/_my-gone.md', '.claude/skills/my-gone']
        kept = {'.agents/skills/elsewhere': self.home / 'missing',
                '.agents/skills/live': ROOT / 'README.md',
                '.agents/agents/near-miss.md': Path(str(ROOT) + '-other/role.md'),
                '.claude/skills/elsewhere': self.home / 'missing'}
        for rel in stale:
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.home / rel).symlink_to(ROOT / '.agents' / Path(rel).name)
        for rel, target in kept.items():
            (self.home / rel).symlink_to(target)
        preview, _ = self.preview_then_install('--harnesses=claude')
        for rel in stale:
            self.assertIn(('removed', '~/' + rel), reported(preview))
            self.assertFalse((self.home / rel).is_symlink(), rel)
        for rel, target in kept.items():
            self.assertEqual(os.readlink(self.home / rel), str(target))

    def test_grok_reports_added_keys_on_one_line(self):
        grok = self.home / '.grok'
        grok.mkdir()
        (grok / 'config.toml').write_text('[ui]\ntheme = "local"\n')
        for args in (('--harnesses=grok', '--dry-run'), ('--harnesses=grok',)):
            with self.subTest(args=args):
                lines = [line for line in self.install(*args).splitlines()
                         if '~/.grok/config.toml' in line]
                self.assertEqual(len(lines), 1, lines)
                for key in ['ui.screen_mode', 'models.default_reasoning_effort', 'permission.deny']:
                    self.assertIn(key, lines[0])
                self.assertNotIn('ui.theme', lines[0])

    def test_failed_settings_write_keeps_the_old_file_in_place(self):
        claude = self.home / '.claude'
        claude.mkdir()
        (claude / 'settings.json').write_text('{"custom":true}\n')
        (claude / 'settings.local.json').write_text('{}\n')
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        cp = commands / 'cp'
        cp.write_text('#!/bin/sh\ncase "$2" in */settings.json.tmp.*) exit 1 ;; esac\n'
                      f'exec {shutil.which("cp")} "$@"\n')
        cp.chmod(0o755)
        self.env['PATH'] = f"{commands}{os.pathsep}{self.env['PATH']}"
        result = subprocess.run(['/bin/bash', str(ROOT / 'install.sh'), '--agents', '--harnesses=claude'],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((claude / 'settings.json').read_text(), '{"custom":true}\n')
        self.assertEqual(list(claude.glob('settings.json.bak*')), [])
        self.assertEqual(list(claude.glob('settings.json.tmp.*')), [])
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_preview_without_jq_says_it_did_not_compare(self):
        self.install('--harnesses=claude')
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['awk', 'basename', 'cat', 'cmp', 'dirname', 'grep', 'mktemp', 'readlink', 'rm', 'tail']:
            (commands / name).symlink_to(shutil.which(name))
        self.env['PATH'] = str(commands)
        before = self.snapshot()
        output = self.install('--harnesses=claude', '--dry-run')
        self.assertIn('Did not compare the content of ~/.claude/settings.json: jq is missing.', output)
        self.assertEqual(reported(output), set())
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
