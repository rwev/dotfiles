"""Run the installer only in isolated homes. Python is a test dependency only."""
import re
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import json
import tomllib
import shutil
import shlex

ROOT = Path(__file__).resolve().parents[1]
ASK_COMMANDS = [
    'git push *--force*', 'git push -f', 'git push -f *', 'git push * -f',
    'git push * -f *', 'git reset --hard', 'git reset --hard *',
    'rm -rf', 'rm -rf *', 'rm -fr', 'rm -fr *',
]
ASK_RULES = [f'Bash({command})' for command in ASK_COMMANDS]
GROK_DEFAULTS = {
    'models': {'default_reasoning_effort': 'high'},
    'memory': {'enabled': False},
    'memory_v2': {'enabled': False},
    'ui': {'screen_mode': 'fullscreen', 'theme': 'dark',
           'permission_mode': 'always-approve', 'max_thoughts_width': 120,
           'yolo': True, 'compact_mode': True, 'show_timeline': True,
           'page_flip_on_send': False, 'show_thinking_blocks': True,
           'status_line': {'type': 'command', 'command': '~/.grok/statusline.sh'}},
    'toolset': {'ask_user_question': {'timeout_secs': 600}},
    'subagents': {'enabled': True},
    'features': {'active_agent_messages': True, 'subagent_model_inheritance': True},
    'sandbox': {'profile': 'off'},
    'compat': {'claude': {'agents': False}},
    'permission': {'deny': [
        'Read(**/.env)', 'Read(**/.env.*)', 'Read(secrets/**)',
        'Read(**/*.pem)', 'Read(**/*.key)', 'Read(**/id_rsa)',
        'Read(**/id_ed25519)', 'Read(**/credentials.json)',
        'Read(**/.ssh/**)', 'Read(**/.aws/credentials)',
    ], 'ask': ASK_RULES},
}


def grok_defaults_with(overrides):
    defaults = json.loads(json.dumps(GROK_DEFAULTS))

    def merge(base, local):
        for key, value in local.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                merge(base[key], value)
            else:
                base[key] = value

    merge(defaults, overrides)
    return defaults


def plain_scalars_with_colon_space(frontmatter):
    offenders = []
    for raw in frontmatter.splitlines():
        body = raw.strip()
        if not body or body == '---' or body.startswith('- {'):
            continue
        value = body.partition(': ')[2].strip()
        if value and value[0] not in '"\'|>{[' and ': ' in value:
            offenders.append(value)
    return offenders


class InstallerTests(unittest.TestCase):
    def setUp(self):
        # The installer refuses directory symlinks, and a sandbox can set TMPDIR below the /tmp link.
        self.tmp = tempfile.TemporaryDirectory(prefix="agents-install-",
                                               dir=os.path.realpath(tempfile.gettempdir()))
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home with ' quotes $ and `ticks`"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in {
            'CLAUDE_CONFIG_DIR', 'COPILOT_HOME', 'XDG_CONFIG_HOME',
            'GROK_HOME', 'XDG_DATA_HOME'}}
        self.env['HOME'] = str(self.home)
        self.root = ROOT

    def install(self, *args, ok=True):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents', *args],
                                env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def snapshot(self):
        return {str(p.relative_to(self.home)): ('link', os.readlink(p)) if p.is_symlink()
                else ('dir',) if p.is_dir() else ('file', p.read_bytes())
                for p in self.home.rglob('*')}

    def copy_repo(self):
        # A whole-tree copy fails on the unreadable placeholders that a sandbox leaves in the checkout.
        fixture = Path(self.tmp.name) / 'repo'
        fixture.mkdir()
        shutil.copytree(ROOT / 'install', fixture / 'install')
        for folder in ['.agents', '.opencode/templates', '.claude/templates', '.copilot']:
            shutil.copytree(ROOT / folder, fixture / folder)
        for path in ['install.sh', '.claude/settings.json', '.claude/statusline.sh',
                     '.claude/claude-issue-runner.sh', '.claude/keepalive-check.sh',
                     '.claude/post-merge.sh', '.opencode/opencode.json']:
            target = fixture / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, target)
        return fixture

    def test_clean_and_idempotent(self):
        self.install('--harnesses=claude,opencode,copilot')
        self.assertEqual(len(list((self.home / '.agents/skills').iterdir())), 17)
        for path in ['.claude/CLAUDE.md',
                     '.config/opencode/AGENTS.md', '.copilot/copilot-instructions.md']:
            text = (self.home / path).read_text()
            self.assertIn('Global rules', text)
            self.assertNotIn('\nname:', text)
            self.assertEqual(text.count('## Tone'), 0 if path.startswith(('.claude', '.config')) else 1)
        for harness, suffix in [('.claude', '.md'),
                                 ('.config/opencode', '.md'), ('.copilot', '.agent.md')]:
            for role in ['implementer', 'reviewer', 'security-reviewer', 'explorer',
                         'drafter', 'editor', 'checker']:
                path = self.home / harness / 'agents' / ('_my-' + role + suffix)
                self.assertIn('## Process', path.read_text())
        before = self.snapshot()
        self.install('--harnesses=claude,opencode,copilot')
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.home / '.zshrc').exists())
        self.assertFalse((self.home / '.grok').exists())
        self.assertFalse((self.home / '.pi').exists())
        self.assertFalse((self.home / '.copilot/config.json').exists())
        self.assertEqual(json.loads((self.home / '.claude/settings.json').read_text()),
                         json.loads((ROOT / '.claude/settings.json').read_text()))
        self.assertEqual(json.loads((self.home / '.config/opencode/opencode.json').read_text()),
                         json.loads((ROOT / '.opencode/opencode.json').read_text()))

    def test_retired_agents_are_removed_on_upgrade(self):
        marker = '<!-- Generated by dotfiles/install.sh -->\n'
        names = ['_my-enforcer', '_my-tightener']
        generated = {f'{base}/{name}{suffix}' for name in names
                     for base, suffix in [('.claude/agents', '.md'), ('.config/opencode/agents', '.md'),
                                          ('.copilot/agents', '.agent.md'), ('.grok/agents', '.md')]}
        for rel in generated:
            path = self.home / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('old\n\n' + marker)
        edited = self.home / '.claude/agents/_my-tightener.md'
        edited.write_text('my own role\n')
        generated.discard('.claude/agents/_my-tightener.md')
        links = []
        for name in names:
            link = self.home / f'.agents/agents/{name}.md'
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(ROOT / f'.agents/agents/{name}.md')
            links.append(link)
        self.install('--harnesses=claude,opencode,copilot,grok')
        for link in links:
            self.assertFalse(link.is_symlink())
        self.assertEqual(edited.read_text(), 'my own role\n')
        for rel in generated:
            self.assertFalse((self.home / rel).exists(), rel)
        for path in self.home.rglob('*'):
            self.assertTrue(path.exists() or not path.is_symlink(), f'dangling: {path}')

    def test_targets_and_bad_args(self):
        for arg in ['--bogus', '--harnesses=', '--harnesses=bad', '--harnesses=claude,', '--harnesses=none,opencode']:
            self.install(arg, ok=False)
            self.assertEqual(self.snapshot(), {})
        for tool in ['gemini', 'amp', 'codex', 'pi']:
            result = self.install('--harnesses=claude,' + tool, ok=False)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stderr,
                             f'[error] Unknown harness: {tool} (valid: claude, opencode, copilot, grok, none)\n'
                             'Run bash install.sh --help for options.\n')
            self.assertEqual(self.snapshot(), {})
        self.install('--harnesses=none')
        self.assertTrue((self.home / '.agents/exports/default.md').exists())
        self.assertFalse((self.home / '.claude').exists())

    def test_dry_run(self):
        self.install('--dry-run')
        self.assertEqual(self.snapshot(), {})
        self.install()
        before = self.snapshot()
        self.install('--dry-run', '--harnesses=opencode,copilot')
        self.assertEqual(before, self.snapshot())

    def test_agent_worktrees_are_ignored_once(self):
        ignore = self.home / '.config/git/ignore'
        self.install('--dry-run')
        self.assertFalse(ignore.exists())
        ignore.parent.mkdir(parents=True)
        ignore.write_text('*.local')
        self.install('--harnesses=none')
        self.install('--harnesses=none')
        self.assertEqual(ignore.read_text(), '*.local\n**/.claude/worktrees/\n')

    def test_harness_summary(self):
        hint = 'Add them with --harnesses='
        for args, installed, excluded, example in [
            ((), 'Installed harnesses: claude, grok',
             'opencode, copilot', 'claude,grok,opencode,copilot'),
            (('--dry-run',), 'Would install harnesses: claude, grok',
             'opencode, copilot', 'claude,grok,opencode,copilot'),
            (('--harnesses=grok,opencode',), 'Installed harnesses: opencode, grok',
             'claude, copilot', 'opencode,grok,claude,copilot'),
            (('--harnesses=claude,opencode,copilot',),
             'Installed harnesses: claude, opencode, copilot',
             'grok', 'claude,opencode,copilot,grok'),
            (('--harnesses=none',), 'Installed harnesses: none (shared layer only)',
             'claude, opencode, copilot, grok', 'claude,opencode,copilot,grok'),
        ]:
            with self.subTest(args=args):
                output = self.install(*args).stdout
                self.assertEqual(output.count(f'\n{installed}\n'), 1)
                self.assertEqual(output.count(f'\nExcluded harnesses: {excluded}. {hint}{example}\n'), 1)
                self.assertEqual(output.count(hint), 1)
        output = self.install('--harnesses=claude,opencode,copilot,grok').stdout
        self.assertIn('\nInstalled harnesses: claude, opencode, copilot, grok\n', output)
        self.assertIn('\nExcluded harnesses: none\n', output)
        self.assertNotIn(hint, output)

    def test_custom_homes(self):
        for key, folder in [('CLAUDE_CONFIG_DIR', 'claude'),
                            ('COPILOT_HOME', 'copilot'), ('XDG_CONFIG_HOME', 'config')]:
            self.env[key] = str(self.home / folder)
        self.install('--harnesses=claude,opencode,copilot')
        for path in ['claude/CLAUDE.md', 'copilot/copilot-instructions.md',
                     'config/opencode/AGENTS.md']:
            self.assertTrue((self.home / path).is_file(), path)
        settings = json.loads((self.home / 'claude/settings.json').read_text())
        result = subprocess.run(['bash', '-c', "printf '%s' " + settings['statusLine']['command']], capture_output=True, text=True)
        self.assertEqual(result.stdout, str(self.home / 'claude/statusline.sh'))
        self.assertEqual(result.stderr, '')
        for name in ['claude-issue-runner.sh', 'keepalive-check.sh', 'post-merge.sh']:
            script = self.home / 'claude' / name
            self.assertEqual(script.resolve(), ROOT / '.claude' / name)
            self.assertTrue(os.access(script, os.X_OK), name)

    def test_grok_default_and_idempotent(self):
        self.install()
        grok = self.home / '.grok'
        instructions = (grok / 'AGENTS.md').read_text()
        self.assertIn('Global rules', instructions)
        self.assertEqual(instructions.count('## Tone'), 1)
        self.assertIn('Supply the path to a written diff file and test results', instructions)
        self.assertIn('cannot run git or tests', instructions)
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()),
                         GROK_DEFAULTS)
        read_tools = {'read_file', 'grep', 'list_dir', 'todo_write'}
        for role in ['implementer', 'reviewer', 'security-reviewer', 'explorer',
                     'drafter', 'editor', 'checker']:
            name = '_my-' + role
            text = (grok / 'agents' / (name + '.md')).read_text()
            _, header, body = text.split('---', 2)
            metadata = dict(line.split(': ', 1) for line in header.strip().splitlines())
            self.assertEqual(metadata['name'], name)
            expected_tools = {
                'implementer': read_tools | {'search_replace', 'run_terminal_cmd'},
                'reviewer': read_tools,
                'security-reviewer': read_tools | {'web_search', 'web_fetch'},
                'explorer': {'read_file', 'grep', 'list_dir', 'run_terminal_cmd', 'web_search', 'web_fetch'},
                'drafter': read_tools | {'search_replace'},
                'editor': read_tools,
                'checker': read_tools | {'web_fetch'},
            }[role]
            self.assertEqual(set(metadata['tools'].split(', ')), expected_tools)
            if role != 'implementer':
                self.assertEqual(set(metadata['disallowedTools'].split(', ')), {'search_tool', 'use_tool'})
                self.assertEqual(metadata['mcpInheritance'], 'none')
            self.assertNotIn('## Subagent review context', body)
            shared_body = (ROOT / '.agents/agents' / (name + '.md')).read_text().split('---', 2)[2]
            self.assertTrue(body.endswith(shared_body.lstrip('\n')))
        self.assertEqual(len(list((self.home / '.agents/skills').iterdir())), 17)
        self.assertFalse((grok / 'skills').exists())
        self.assertTrue((grok / 'statusline.sh').is_symlink())
        self.assertEqual((grok / 'statusline.sh').resolve(), ROOT / '.grok' / 'statusline.sh')
        self.assertTrue(os.access(grok / 'statusline.sh', os.X_OK))
        self.assertTrue((self.home / '.claude/CLAUDE.md').is_file())
        for path in ['.config/opencode', '.copilot', '.pi']:
            self.assertFalse((self.home / path).exists(), path)
        before = self.snapshot()
        self.install()
        self.assertEqual(before, self.snapshot())

    def test_grok_custom_home(self):
        grok = self.home / 'custom grok'
        self.env['GROK_HOME'] = str(grok)
        self.install('--harnesses=grok')
        self.assertTrue((grok / 'AGENTS.md').is_file())
        self.assertTrue((grok / 'agents/_my-reviewer.md').is_file())
        self.assertTrue((grok / 'config.toml').is_file())
        self.assertFalse((grok / '.grok').exists())
        self.assertFalse((grok / 'skills').exists())
        self.assertFalse((self.home / '.grok').exists())
        self.assertTrue((self.home / '.agents/skills/my-test/SKILL.md').is_file())

    def test_grok_custom_home_statusline_command_is_shell_safe(self):
        grok = self.home / "custom grok ' $dollars `ticks`"
        self.env['GROK_HOME'] = str(grok)
        for initial in [None, '[ui.status_line]\ntype = "command"\n']:
            with self.subTest(initial=initial):
                if initial is not None:
                    (grok / 'config.toml').write_text(initial)
                self.install('--harnesses=grok')
                config = tomllib.loads((grok / 'config.toml').read_text())
                command = config['ui']['status_line']['command']
                self.assertEqual(shlex.split(command), [str(grok / 'statusline.sh')])
                payload = json.dumps({'model': {'display_name': 'safe model'}})
                result = subprocess.run(['sh', '-c', command], input=payload, env=self.env,
                                        capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, 'safe model', ''))
                before = self.snapshot()
                self.install('--harnesses=grok')
                self.assertEqual(before, self.snapshot())
        (grok / 'config.toml').write_text('[ui.status_line]\ntype = "builtin"\ncommand = "local command"\n')
        self.install('--harnesses=grok')
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text())['ui']['status_line'],
                         {'type': 'builtin', 'command': 'local command'})

    def test_grok_dry_run(self):
        self.install('--harnesses=grok', '--dry-run')
        self.assertEqual(self.snapshot(), {})
        self.install('--harnesses=grok')
        before = self.snapshot()
        self.install('--harnesses=grok', '--dry-run')
        self.assertEqual(before, self.snapshot())

    def test_grok_preserves_local_instructions_config_and_runtime(self):
        grok = self.home / '.grok'
        grok.mkdir()
        (grok / 'AGENTS.md').write_text('existing Grok instructions\n')
        (grok / 'AGENTS.local.md').write_text('local Grok instructions\n')
        runtime = {}
        for path in ['auth.json', 'sessions/session.json', 'cache/data', 'agents/custom.md',
                     'skills/custom/SKILL.md', 'hooks/custom.json']:
            target = grok / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('placeholder local content\n')
            runtime[target] = target.read_bytes()
        config = 'model = "local-choice"\n[compat.claude]\nagents = true\nskills = false\n'
        (grok / 'config.toml').write_text(config)
        self.install('--harnesses=claude,grok')
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()),
                         grok_defaults_with(tomllib.loads(config)))
        instructions = (grok / 'AGENTS.md').read_text()
        self.assertIn('existing Grok instructions', instructions)
        self.assertIn('local Grok instructions', instructions)
        self.assertEqual((grok / 'AGENTS.md.bak').read_text(), 'existing Grok instructions\n')
        for path, content in runtime.items():
            self.assertEqual(path.read_bytes(), content)
        before = self.snapshot()
        self.install('--harnesses=claude,grok')
        self.assertEqual(before, self.snapshot())

    def test_grok_adds_only_missing_defaults(self):
        grok = self.home / '.grok'
        grok.mkdir()
        config = 'model = "local-choice"\n[compat.claude]\nskills = false\nhooks = true\n[ui]\ntheme = "local"\n'
        (grok / 'config.toml').write_text(config)
        self.install('--harnesses=grok')
        expected = grok_defaults_with(tomllib.loads(config))
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()), expected)
        before = self.snapshot()
        self.install('--harnesses=grok')
        self.assertEqual(before, self.snapshot())

    def test_grok_preserves_all_local_runtime_defaults(self):
        grok = self.home / '.grok'
        grok.mkdir()
        config = '\n'.join([
            'model = "local-choice"',
            '[models]', 'default_reasoning_effort = "low"',
            '[memory]', 'enabled = true', '[memory_v2]', 'enabled = true',
            '[ui]', 'screen_mode = "minimal"', 'theme = "local"',
            'permission_mode = "ask"', 'max_thoughts_width = 80', 'yolo = false',
            'compact_mode = false', 'show_timeline = false',
            'page_flip_on_send = true', 'show_thinking_blocks = false',
            '[ui.status_line]', 'type = "disabled"', 'command = "local-script"',
            '[toolset.ask_user_question]', 'timeout_secs = 120',
            '[subagents]', 'enabled = false',
            '[features]', 'active_agent_messages = false',
            'subagent_model_inheritance = false',
            '[sandbox]', 'profile = "read-only"',
            '[compat.claude]', 'agents = true',
            '[permission]', 'deny = [', '  "Read(local/**)",', ']',
            'ask = [', '  "Bash(local *)",', ']', '',
        ])
        (grok / 'config.toml').write_text(config)
        self.install('--harnesses=grok')
        self.assertEqual((grok / 'config.toml').read_text(), config)
        before = self.snapshot()
        self.install('--harnesses=grok')
        self.assertEqual(before, self.snapshot())

    def test_ask_rules_match_in_every_harness(self):
        claude = json.loads((ROOT / '.claude/settings.json').read_text())
        opencode = json.loads((ROOT / '.opencode/opencode.json').read_text())
        grok = tomllib.loads((ROOT / '.grok/config.toml').read_text())
        self.assertEqual(claude['permissions']['ask'], ASK_RULES)
        self.assertEqual(grok['permission']['ask'], ASK_RULES)
        bash = opencode['permission']['bash']
        self.assertEqual(list(bash), ['*'] + ASK_COMMANDS)
        self.assertEqual(set(bash.values()), {'allow', 'ask'})
        # Grok and older Claude builds do not match the bare command with ` *`.
        for bare in ('git push -f', 'git reset --hard', 'rm -rf', 'rm -fr'):
            self.assertIn(bare, ASK_COMMANDS)

    def test_claude_denies_reading_keys_in_the_home_folder(self):
        self.install('--harnesses=claude')
        settings = json.loads((self.home / '.claude/settings.json').read_text())
        for rule in ['Read(~/.ssh/**)', 'Read(~/.aws/**)']:
            self.assertIn(rule, settings['permissions']['deny'])

    def test_claude_headless_run_settings(self):
        self.install('--harnesses=claude')
        settings = json.loads((self.home / '.claude/settings.json').read_text())
        self.assertEqual(settings.get('env'), {'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS': '1800000'})
        self.assertIs(settings['sandbox'].get('allowUnsandboxedCommands'), False)
        self.assertNotIn('effortLevel', settings)

    def test_claude_sandbox_reaches_github(self):
        self.install('--harnesses=claude')
        sandbox = json.loads((self.home / '.claude/settings.json').read_text())['sandbox']
        self.assertIs(sandbox.get('enableWeakerNetworkIsolation'), True)
        self.assertEqual(sandbox['network']['allowedDomains'], ['github.com', 'api.github.com'])

    def test_local_sandbox_lists_add_to_the_defaults(self):
        directory = self.home / '.claude'
        directory.mkdir()
        ssh = {'path': '~/.ssh', 'mode': 'deny'}
        aws = {'path': '~/.aws/credentials', 'mode': 'deny'}
        netrc = {'path': '~/.netrc', 'mode': 'deny'}
        override = json.dumps({
            'sandbox': {'excludedCommands': ['mine *', 'gh *', 'mine *'],
                        'network': {'allowedDomains': ['example.com']},
                        'filesystem': {'allowWrite': []},
                        'credentials': {'files': [netrc, ssh]}},
            'permissions': {'ask': ['Bash(mine)']}})
        (directory / 'settings.local.json').write_text(override)
        self.install('--harnesses=claude')
        settings = json.loads((directory / 'settings.json').read_text())
        sandbox = settings['sandbox']
        self.assertEqual(sandbox['excludedCommands'], [
            'gh *', 'git push -u origin HEAD', 'git branch --set-upstream-to=*',
            'bash ~/.agents/skills/my-worktrees/clean.sh *', 'mine *'])
        self.assertEqual(sandbox['network']['allowedDomains'],
                         ['github.com', 'api.github.com', 'example.com'])
        self.assertEqual(sandbox['filesystem']['allowWrite'], ['/private/var/folders'])
        self.assertEqual(sandbox['credentials']['files'], [ssh, aws, netrc])
        self.assertEqual(settings['permissions']['ask'], ['Bash(mine)'])
        self.assertEqual((directory / 'settings.local.json').read_text(), override)
        before = self.snapshot()
        self.install('--harnesses=claude')
        self.assertEqual(before, self.snapshot())

    def test_local_null_does_not_remove_sandbox_list_defaults(self):
        directory = self.home / '.claude'
        directory.mkdir()
        defaults = json.loads((ROOT / '.claude/settings.json').read_text())['sandbox']
        for override in [{'sandbox': {'excludedCommands': None}},
                         {'sandbox': {'network': None}},
                         {'sandbox': None}]:
            with self.subTest(override=override):
                (directory / 'settings.local.json').write_text(json.dumps(override))
                self.install('--harnesses=claude')
                sandbox = json.loads((directory / 'settings.json').read_text())['sandbox']
                self.assertEqual(sandbox['excludedCommands'], defaults['excludedCommands'])
                self.assertEqual(sandbox['network']['allowedDomains'],
                                 defaults['network']['allowedDomains'])
        (directory / 'settings.local.json').write_text('{"sandbox":"off"}')
        self.install('--harnesses=claude')
        self.assertEqual(json.loads((directory / 'settings.json').read_text())['sandbox'], 'off')

    def test_app_changes_to_sandbox_lists_keep_only_local_entries(self):
        directory = self.home / '.claude'
        directory.mkdir()
        live, local = directory / 'settings.json', directory / 'settings.local.json'
        local.write_text('{"sandbox":{"excludedCommands":["mine *","old *"]}}')
        self.install('--harnesses=claude')
        settings = json.loads(live.read_text())
        commands = settings['sandbox']['excludedCommands']
        commands.remove('gh *')
        commands.remove('old *')
        commands.append('app *')
        settings['sandbox']['network']['allowedDomains'].append('app.example.com')
        live.write_text(json.dumps(settings))
        result = self.install('--harnesses=claude')
        self.assertEqual(json.loads(local.read_text()), {'sandbox': {
            'excludedCommands': ['mine *', 'app *'],
            'network': {'allowedDomains': ['app.example.com']}}})
        self.assertIn('gh *', json.loads(live.read_text())['sandbox']['excludedCommands'])
        self.assertIn('this repo sets them again: sandbox.excludedCommands\n', result.stdout)
        before = self.snapshot()
        self.install('--harnesses=claude')
        self.assertEqual(before, self.snapshot())

    def test_first_run_does_not_report_a_sandbox_list_that_only_grows(self):
        self.install('--harnesses=claude')
        directory = self.home / '.claude'
        (directory / 'settings.generated.json').unlink()
        live = directory / 'settings.json'
        settings = json.loads(live.read_text())
        settings['sandbox']['excludedCommands'] = ['gh *']
        settings['sandbox']['network']['allowedDomains'] = ['lost.example.com']
        settings['sandbox']['filesystem']['allowWrite'] = None
        live.write_text(json.dumps(settings))
        result = self.install('--harnesses=claude')
        self.assertIn('Replacing these values in ~/.claude/settings.json: sandbox.network.allowedDomains.',
                      result.stdout)

    def test_grok_multiline_deny_insertion(self):
        grok = self.home / '.grok'
        grok.mkdir()
        config = '[permission]\nallow = ["Bash(cargo test *)"]\n[ui]\ntheme = "local"\n'
        (grok / 'config.toml').write_text(config)
        self.install('--harnesses=grok')
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()),
                         grok_defaults_with(tomllib.loads(config)))
        before = self.snapshot()
        self.install('--harnesses=grok')
        self.assertEqual(before, self.snapshot())

    def test_grok_preserves_alternate_runtime_syntax(self):
        grok = self.home / '.grok'
        grok.mkdir()
        configs = [
            'ui = { theme = "local" }\n',
            'ui.theme = "local"\n',
            '["ui"]\ntheme = "local"\n',
            '[ui]\n"\\u0074heme" = "local"\n',
            '[toolset]\nask_user_question = { timeout_secs = 120 }\n',
            '[toolset]\nask_user_question.timeout_secs = 120\n',
            'toolset.ask_user_question = { timeout_secs = 120 }\n',
            'memory = false\n',
            '[toolset]\nask_user_question = false\n',
            'note = """\n[ui]\ntheme = "local"\n"""\n',
            'note = """unterminated\n[ui]\n',
            '[ui\ntheme = "local"\n',
        ]
        for config in configs:
            with self.subTest(config=config):
                (grok / 'config.toml').write_text(config)
                self.install('--harnesses=grok')
                self.assertEqual((grok / 'config.toml').read_text(), config)
                before = self.snapshot()
                self.install('--harnesses=grok')
                self.assertEqual(before, self.snapshot())

    def test_grok_preserves_multiline_strings_inside_arrays(self):
        grok = self.home / '.grok'
        grok.mkdir()
        config = grok / 'config.toml'
        external = self.home / 'external.toml'
        for delimiter in ['"""', "'" * 3]:
            for linked in [False, True]:
                with self.subTest(delimiter=delimiter, linked=linked):
                    original = ('[custom]\nnotes = [' + delimiter +
                                '\n[ui]\n[other]\nkeep this text\n' + delimiter + ']\n').encode()
                    if config.exists() or config.is_symlink():
                        config.unlink()
                    if linked:
                        external.write_bytes(original)
                        config.symlink_to(external)
                    else:
                        config.write_bytes(original)
                    self.install('--harnesses=grok')
                    self.assertEqual(config.read_bytes(), original)
                    self.assertEqual(config.is_symlink(), linked)
                    self.assertEqual(list(grok.glob('config.toml.bak*')), [])
                    if linked:
                        self.assertEqual(external.read_bytes(), original)
                    before = self.snapshot()
                    self.install('--harnesses=grok')
                    self.assertEqual(before, self.snapshot())

    def test_toml_default_preserves_literal_paths(self):
        config = self.home / 'config.toml'
        config.write_text('[ui]\ntheme = "local"\n')
        literal_path = str(self.home / r'folder\name')
        line = 'command = ' + json.dumps(literal_path)
        result = subprocess.run([
            'bash', '-c',
            'source "$1"; toml_insert_default "$2" ui "$3"',
            'test-default', str(ROOT / 'install/agent-config.sh'), str(config), line,
        ], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(tomllib.loads(result.stdout),
                         {'ui': {'theme': 'local', 'command': literal_path}})
        self.assertEqual(config.read_text(), '[ui]\ntheme = "local"\n')

    def test_grok_shell_aliases(self):
        aliases = '\n'.join(line for line in (ROOT / '.zshrc').read_text().splitlines()
                            if line.startswith('alias gr'))
        shell = ['zsh', '-f'] if shutil.which('zsh') else ['bash', '--norc', '--noprofile']
        result = subprocess.run([*shell, '-c', aliases + '\nalias grk grkc grkr'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line.removeprefix('alias ') for line in result.stdout.splitlines()]
        self.assertEqual(lines, [
            "grk='grok --always-approve'",
            "grkc='grok --continue --always-approve'",
            "grkr='grok --resume --always-approve'",
        ])

    def test_grok_preserves_alternate_compat_syntax(self):
        grok = self.home / '.grok'
        grok.mkdir()
        for config in ['compat.claude.agents = true\n',
                       '"compat".claude.agents = true\n',
                       '[compat]\nclaude = { agents = true, skills = false }\n',
                       '["compat"."claude"]\nagents = true\n',
                       '["\\u0063ompat".claude]\nagents = true\n',
                       '"\\u0063ompat".claude.agents = true\n',
                       'compat."\\u0063laude".agents = true\n',
                       '[compat.claude]\n"\\u0061gents" = true\n',
                       '[compat.claude]\n"agents" = true\n']:
            with self.subTest(config=config):
                (grok / 'config.toml').write_text(config)
                self.install('--harnesses=grok')
                self.assertEqual((grok / 'config.toml').read_text(), config)
                self.assertEqual(tomllib.loads(config)['compat']['claude']['agents'], True)
                before = self.snapshot()
                self.install('--harnesses=grok')
                self.assertEqual(before, self.snapshot())

    def test_grok_escaped_config_names_preserve_symlink(self):
        grok = self.home / '.grok'
        grok.mkdir()
        external = self.home / 'external.toml'
        original = '["\\u0063ompat".claude]\nagents = true\n'
        external.write_text(original)
        config = grok / 'config.toml'
        config.symlink_to(external)
        self.install('--harnesses=grok')
        self.assertTrue(config.is_symlink())
        self.assertEqual(external.read_text(), original)
        self.assertEqual(config.read_text(), original)
        self.assertEqual(list(grok.glob('config.toml.bak*')), [])
        before = self.snapshot()
        self.install('--harnesses=grok')
        self.assertEqual(before, self.snapshot())

    def test_grok_config_symlink_preserves_external_content(self):
        grok = self.home / '.grok'
        grok.mkdir()
        external = self.home / 'external.toml'
        original = 'model = "local-choice"\n[compat.claude]\nskills = false\n'
        external.write_text(original)
        config = grok / 'config.toml'
        config.symlink_to(external)
        self.install('--harnesses=grok')
        self.assertEqual(external.read_text(), original)
        self.assertFalse(config.is_symlink())
        self.assertTrue((grok / 'config.toml.bak').is_symlink())
        self.assertEqual(tomllib.loads(config.read_text())['compat']['claude'],
                         {'skills': False, 'agents': False})
        original = config.read_text().replace('agents = false', 'agents = true')
        external.write_text(original)
        config.unlink()
        config.symlink_to(external)
        self.install('--harnesses=grok')
        self.assertTrue(config.is_symlink())
        self.assertEqual(external.read_text(), original)

    def test_grok_unknown_directory_links_are_not_written_through(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'sentinel').write_text('untouched\n')
        grok = self.home / '.grok'
        grok.symlink_to(outside)
        result = self.install('--harnesses=grok', ok=False)
        self.assertIn('Refusing to write through directory symlink', result.stderr)
        self.assertEqual({p.name for p in outside.iterdir()}, {'sentinel'})
        grok.unlink()
        grok.mkdir()
        (grok / 'agents').symlink_to(outside)
        result = self.install('--harnesses=grok', ok=False)
        self.assertIn('Refusing to write through directory symlink', result.stderr)
        self.assertEqual({p.name for p in outside.iterdir()}, {'sentinel'})
        self.assertEqual((outside / 'sentinel').read_text(), 'untouched\n')

    @unittest.skipUnless(shutil.which('grok'), 'Grok CLI is not installed')
    def test_grok_native_discovery(self):
        cwd = Path(self.tmp.name) / 'project'
        cwd.mkdir()
        for custom in [False, True]:
            with self.subTest(custom_home=custom):
                if custom:
                    self.env['GROK_HOME'] = str(self.home / 'custom grok')
                self.install('--harnesses=claude,grok')
                env = {k: v for k, v in self.env.items() if not k.startswith('GROK_')}
                if custom:
                    env['GROK_HOME'] = self.env['GROK_HOME']
                for env_override in [False, True]:
                    if env_override:
                        env['GROK_CLAUDE_AGENTS_ENABLED'] = 'false'
                    command = [shutil.which('grok'), 'inspect', '--json']
                    result = subprocess.run(command, env=env, cwd=cwd,
                                            capture_output=True, text=True, timeout=30)
                    if result.returncode != 0:
                        self.assertEqual(result.stderr,
                                         'error: this sandbox could not enforce its deny list on Linux: '
                                         'bwrap exec failed: No such file or directory (os error 2). '
                                         'Install bubblewrap with `apt install -y bubblewrap`. '
                                         'Refusing to start with denied paths unprotected.\n')
                        self.assertEqual(result.stdout, '')
                        # Check discovery only after verifying fail-closed sandbox startup.
                        command[1:1] = ['--sandbox', 'off']
                        result = subprocess.run(command, env=env, cwd=cwd,
                                                capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    report = json.loads(result.stdout)
                    self.assertTrue({'_my-implementer', '_my-reviewer', '_my-security-reviewer', '_my-explorer',
                                     '_my-drafter', '_my-editor', '_my-checker'} <=
                                    {agent['name'] for agent in report['agents']})
                    installed = {p.name for p in (ROOT / '.agents/skills').iterdir()} - {'my-ai-toolkit'}
                    names = {skill['name'] for skill in report['skills']}
                    self.assertTrue(installed <= names)
                    self.assertNotIn('my-ai-toolkit', names)
                    active = [entry for entry in report['projectInstructions'] if not entry.get('disabled')]
                    paths = [entry['path'] for entry in active]
                    grok = Path(self.env.get('GROK_HOME', self.home / '.grok'))
                    self.assertEqual(tomllib.loads((grok / 'config.toml').read_text())['sandbox'],
                                     {'profile': 'off'})
                    self.assertGreaterEqual(report['permissions']['loaded'],
                                            len(GROK_DEFAULTS['permission']['deny']))
                    self.assertEqual(report['permissions']['skipped'], [])
                    hooks = [hook for hook in report.get('hooks', []) if hook['event'] == 'notification']
                    self.assertEqual(hooks, [])
                    self.assertIn(str(grok / 'config.toml') + ' (config)',
                                  report['permissions']['sources'])
                    self.assertIn(str(grok / 'AGENTS.md'), paths)
                    self.assertNotIn(str(self.home / '.claude/CLAUDE.md'), paths)
                    instructions = '\n'.join(Path(path).read_text() for path in paths)
                    self.assertEqual(instructions.count('# Global rules'), 1)
                    self.assertEqual(instructions.count('## Tone'), 1)

    def test_overrides_and_migration(self):
        copilot = self.home / '.copilot'
        copilot.mkdir()
        (copilot / 'copilot-instructions.md').write_text('old custom\n')
        (copilot / 'copilot-instructions.local.md').write_text('local custom\n')
        (copilot / 'copilot-instructions.md.bak').write_text('prior backup\n')
        opencode = self.home / '.config/opencode'
        opencode.mkdir(parents=True)
        (opencode / 'opencode.json').write_text(json.dumps({'instructions': [
            '~/.claude/output-styles/my-humble-servant.md', 'extra.md'], 'model': 'custom'}))
        claude = self.home / '.claude'
        claude.mkdir()
        (claude / 'settings.local.json').write_text(json.dumps({'model': 'custom', 'permissions': {'deny': ['local']}}))
        (claude / 'skills').symlink_to(ROOT / '.claude/skills')
        (claude / 'agents').symlink_to(ROOT / '.claude/agents')
        (claude / 'output-styles').symlink_to(ROOT / '.claude/output-styles')
        self.install('--harnesses=claude,opencode,copilot')
        self.assertTrue((claude / 'skills').is_dir())
        self.assertFalse((claude / 'skills').is_symlink())
        text = (copilot / 'copilot-instructions.md').read_text()
        self.assertIn('old custom', text)
        self.assertIn('local custom', text)
        self.assertEqual((copilot / 'copilot-instructions.md.bak').read_text(), 'prior backup\n')
        settings = json.loads((claude / 'settings.json').read_text())
        self.assertEqual(settings['permissions']['deny'], ['local'])
        settings = json.loads((opencode / 'opencode.json').read_text())
        self.assertEqual(settings['instructions'], ['~/.agents/personas/my-humble-servant.md', 'extra.md'])
        before = self.snapshot()
        self.install('--harnesses=claude,opencode,copilot')
        self.assertEqual(before, self.snapshot())

    def test_unmanaged_links_and_invalid_json(self):
        external = self.home / 'external'
        external.mkdir()
        (external / 'rules').write_text('external rules\n')
        (external / 'settings').write_text('{bad json')
        claude = self.home / '.claude'
        claude.mkdir()
        (claude / 'CLAUDE.md').symlink_to(external / 'rules')
        (claude / 'settings.json').symlink_to(external / 'settings')
        (claude / 'settings.local.json').write_text('{also bad')
        (claude / 'skills').symlink_to(external)
        before = {p.name: p.read_bytes() for p in external.iterdir()}
        self.install(ok=False)
        self.assertEqual(before, {p.name: p.read_bytes() for p in external.iterdir()})
        (claude / 'skills').unlink()
        self.install()
        self.assertEqual(before, {p.name: p.read_bytes() for p in external.iterdir()})
        self.assertIn('external rules', (claude / 'CLAUDE.md').read_text())
        self.assertTrue(list(claude.glob('settings.local.json.bak*')))
        self.assertTrue(any(p.is_symlink() for p in claude.glob('CLAUDE.md.bak*')))
        self.assertIsInstance(json.loads((claude / 'settings.json').read_text()), dict)

    def test_legacy_unrelated_children(self):
        fixture = self.copy_repo()
        self.root = fixture
        for harness, folder in [('.claude', 'skills'), ('.claude', 'agents'),
                                ('.claude', 'output-styles'), ('.opencode', 'agents')]:
            legacy = fixture / harness / folder
            legacy.mkdir(parents=True, exist_ok=True)
            if folder == 'skills':
                entry = legacy / 'synced/runtime.txt'
                entry.parent.mkdir()
                entry.write_text('runtime skill')
            else:
                (legacy / 'custom.md').write_text('custom runtime')
            dest = self.home / ('.config/opencode' if harness == '.opencode' else harness) / folder
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.symlink_to(legacy)
        self.install('--harnesses=claude,opencode,copilot')
        self.assertEqual((self.home / '.claude/skills/synced/runtime.txt').read_text(), 'runtime skill')
        for path in ['.claude/agents', '.claude/output-styles', '.config/opencode/agents']:
            self.assertEqual((self.home / path / 'custom.md').read_text(), 'custom runtime')
        self.assertEqual((fixture / '.claude/skills/synced/runtime.txt').read_text(), 'runtime skill')
        before = self.snapshot()
        self.install('--harnesses=claude,opencode,copilot')
        self.assertEqual(before, self.snapshot())

    def test_failed_generated_render_keeps_existing_output(self):
        fixture = Path(self.tmp.name) / 'repo'
        fixture.mkdir()
        shutil.copytree(ROOT / 'install', fixture / 'install')
        shutil.copytree(ROOT / '.agents', fixture / '.agents')
        shutil.copy2(ROOT / 'install.sh', fixture / 'install.sh')
        (fixture / '.agents/personas/my-humble-servant.md').unlink()
        self.root = fixture
        export = self.home / '.agents/exports/default.md'
        export.parent.mkdir(parents=True)
        export.write_text('custom export\n')

        self.install('--harnesses=none', ok=False)
        self.assertEqual(export.read_text(), 'custom export\n')
        self.assertEqual(list(export.parent.glob('default.md.bak*')), [])
        self.assertEqual(list(export.parent.glob('default.md.tmp.*')), [])

    def test_failed_json_render_keeps_existing_output(self):
        fixture = Path(self.tmp.name) / 'repo'
        fixture.mkdir()
        shutil.copytree(ROOT / 'install', fixture / 'install')
        shutil.copytree(ROOT / '.agents', fixture / '.agents')
        (fixture / '.claude').mkdir()
        (fixture / '.claude/settings.json').write_text('{bad json')
        shutil.copy2(ROOT / 'install.sh', fixture / 'install.sh')
        self.root = fixture
        settings = self.home / '.claude/settings.json'
        settings.parent.mkdir()
        settings.write_text('custom settings\n')

        self.install('--harnesses=claude', ok=False)
        self.assertEqual(settings.read_text(), 'custom settings\n')
        self.assertEqual(list(settings.parent.glob('settings.json.bak*')), [])
        self.assertEqual(list(settings.parent.glob('settings.json.tmp.*')), [])

    def test_invalid_tracked_json_source_keeps_existing_output(self):
        fixture = Path(self.tmp.name) / 'repo'
        fixture.mkdir()
        shutil.copytree(ROOT / 'install', fixture / 'install')
        shutil.copytree(ROOT / '.agents', fixture / '.agents')
        (fixture / '.claude').mkdir()
        shutil.copy2(ROOT / 'install.sh', fixture / 'install.sh')
        self.root = fixture
        settings = self.home / '.claude/settings.json'
        settings.parent.mkdir()
        settings.write_text('{"custom":true}\n')
        (settings.parent / 'settings.local.json').write_text('{}\n')

        for content in ['null', '[]', '{}\n{}']:
            with self.subTest(content=content):
                (fixture / '.claude/settings.json').write_text(content)
                self.install('--harnesses=claude', ok=False)
                self.assertEqual(settings.read_text(), '{"custom":true}\n')
                self.assertEqual(list(settings.parent.glob('settings.json.bak*')), [])
                self.assertEqual(list(settings.parent.glob('settings.json.tmp.*')), [])
                self.assertEqual(list(settings.parent.glob('settings.json.base.*')), [])

    def test_opencode_standalone_local_migration(self):
        directory = self.home / '.config/opencode'
        directory.mkdir(parents=True)
        local = directory / 'opencode.local.json'
        local.write_text(json.dumps({'instructions': ['extra.md', '~/.claude/output-styles/my-humble-servant.md'],
                                     'permission': {'read': {'custom': 'allow'}}, 'model': 'keep'}))
        self.install('--harnesses=opencode')
        self.assertEqual(json.loads(local.read_text())['instructions'],
                         ['extra.md', '~/.agents/personas/my-humble-servant.md'])
        config = json.loads((directory / 'opencode.json').read_text())
        self.assertEqual(config['model'], 'keep')
        self.assertEqual(config['permission']['read']['custom'], 'allow')
        self.assertFalse((self.home / '.claude').exists())
        before = self.snapshot()
        self.install('--harnesses=opencode')
        self.assertEqual(before, self.snapshot())

    def test_generated_agent_symlink_backup_rotates(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'agent.md').write_text('name = "custom"\n')
        directory = self.home / '.copilot'
        agents = directory / 'agents'
        agents.mkdir(parents=True)
        agent = agents / '_my-reviewer.agent.md'
        agent.symlink_to(outside / 'agent.md')
        backup = agents / '_my-reviewer.agent.md.bak'
        backup.write_text('previous')
        self.install('--harnesses=copilot')
        self.assertEqual((outside / 'agent.md').read_text(), 'name = "custom"\n')
        self.assertEqual(backup.read_text(), 'previous')
        rotated = agents / '_my-reviewer.agent.md.bak.1'
        self.assertTrue(rotated.is_symlink())
        self.assertEqual(os.readlink(rotated), str(outside / 'agent.md'))
        self.assertFalse(agent.is_symlink())
        self.assertIn('## Process', agent.read_text())

    def test_shared_references_link_preserves_existing_directory(self):
        references = self.home / '.agents/references'
        references.mkdir(parents=True)
        (references / 'orchestration.md').write_text('custom\n')
        self.install('--harnesses=none')
        self.assertTrue(references.is_symlink())
        self.assertEqual(os.readlink(references), str(ROOT / '.agents/references'))
        self.assertTrue((references / 'orchestration.md').is_file())
        self.assertEqual((self.home / '.agents/references.bak/orchestration.md').read_text(), 'custom\n')
        before = self.snapshot()
        self.install('--harnesses=none')
        self.assertEqual(before, self.snapshot())

    def test_harness_agent_metadata(self):
        self.install('--harnesses=claude,opencode,copilot,grok')

        def frontmatter(path):
            header = path.read_text().split('---', 2)[1]
            fields = dict(line.split(': ', 1) for line in header.strip().splitlines()
                          if ': ' in line and not line.startswith(' '))
            return fields, header

        implementer_permissions = (
            'permissions:\n'
            '  - { action: edit, resource: "*", effect: allow }\n'
            '  - { action: shell, resource: "*", effect: allow }\n'
            '  - { action: subagent, resource: "*", effect: deny }\n'
        )
        readonly_permissions = (
            'permissions:\n'
            '  - { action: edit, resource: "*", effect: deny }\n'
            '  - { action: shell, resource: "*", effect: allow }\n'
            '  - { action: shell, resource: "git commit*", effect: deny }\n'
            '  - { action: shell, resource: "git checkout*", effect: deny }\n'
            '  - { action: shell, resource: "git reset*", effect: deny }\n'
            '  - { action: shell, resource: "git stash*", effect: deny }\n'
        )
        subagent_deny = '  - { action: subagent, resource: "*", effect: deny }\n'
        drafter_permissions = (
            'permissions:\n'
            '  - { action: edit, resource: "*", effect: allow }\n'
            '  - { action: shell, resource: "*", effect: deny }\n'
            '  - { action: subagent, resource: "*", effect: deny }\n'
        )
        prose_readonly_permissions = (
            'permissions:\n'
            '  - { action: edit, resource: "*", effect: deny }\n'
            '  - { action: shell, resource: "*", effect: deny }\n'
            '  - { action: webfetch, resource: "*", effect: deny }\n'
            '  - { action: websearch, resource: "*", effect: deny }\n'
            '  - { action: subagent, resource: "*", effect: deny }\n'
        )
        for role in ['implementer', 'reviewer', 'security-reviewer', 'explorer',
                     'drafter', 'editor', 'checker']:
            name = '_my-' + role
            canonical = frontmatter(ROOT / '.agents/agents' / (name + '.md'))[0]['description']
            claude = frontmatter(self.home / '.claude/agents' / (name + '.md'))[0]
            copilot = frontmatter(self.home / '.copilot/agents' / (name + '.agent.md'))[0]
            opencode, opencode_header = frontmatter(self.home / '.config/opencode/agents' / (name + '.md'))
            grok = frontmatter(self.home / '.grok/agents' / (name + '.md'))[0]
            for fields in [claude, copilot, opencode, grok]:
                self.assertEqual(fields['description'], canonical)
            claude_tools = set(claude['tools'].split(', '))
            copilot_tools = set(json.loads(copilot['tools']))
            self.assertNotIn('TodoWrite', claude_tools)
            if role == 'explorer':
                self.assertEqual({key: claude.get(key) for key in ['model', 'effort', 'maxTurns']},
                                 {'model': 'sonnet', 'effort': 'medium', 'maxTurns': '30'})
                for path in ['.config/opencode/agents/_my-explorer.md',
                             '.copilot/agents/_my-explorer.agent.md',
                             '.grok/agents/_my-explorer.md']:
                    text = (self.home / path).read_text()
                    for value in ['model: sonnet', 'effort:', 'maxTurns:']:
                        self.assertNotIn(value, text)
            else:
                inherits = role in {'reviewer', 'security-reviewer'}
                self.assertEqual(claude.get('model'), 'inherit' if inherits else None)
            if role == 'checker':
                self.assertIn('WebFetch', claude_tools)
                self.assertNotIn('WebSearch', claude_tools)
                self.assertIn('web', copilot_tools)
            elif role in {'drafter', 'editor'}:
                self.assertFalse({'WebFetch', 'WebSearch'} & claude_tools)
                self.assertNotIn('web', copilot_tools)
                if role == 'editor':
                    self.assertNotIn('Bash', claude_tools)
                    self.assertNotIn('execute', copilot_tools)
            else:
                has_web = role in {'security-reviewer', 'explorer'}
                self.assertEqual({'WebFetch', 'WebSearch'} <= claude_tools, has_web)
                self.assertEqual('web' in copilot_tools, has_web)
            if role == 'implementer':
                opencode_permissions = implementer_permissions
            elif role == 'drafter':
                opencode_permissions = drafter_permissions
            elif role == 'editor':
                opencode_permissions = prose_readonly_permissions
            else:
                opencode_permissions = readonly_permissions
                if role in {'explorer', 'checker'}:
                    opencode_permissions += '  - { action: webfetch, resource: "*", effect: allow }\n'
                opencode_permissions += subagent_deny
            self.assertEqual(opencode['mode'], 'subagent')
            self.assertIn(opencode_permissions, opencode_header)
            self.assertTrue(opencode_header.rstrip().endswith(opencode_permissions.rstrip()))
            if role == 'drafter':
                self.assertTrue({'Write', 'Edit'} <= claude_tools)
                self.assertIn('edit', copilot_tools)
            elif role != 'implementer':
                self.assertFalse({'Write', 'Edit'} & claude_tools)
                self.assertNotIn('edit', copilot_tools)

    def test_agent_frontmatter_plain_scalars(self):
        sentence = "Enforce clean-code principles on one task's diff: shrink cruft and bloat."
        reported = plain_scalars_with_colon_space('description: ' + sentence)
        ignored = plain_scalars_with_colon_space('description: "' + sentence + '"')
        self.assertEqual((reported, ignored), ([sentence], []))
        roots = [
            ROOT / '.agents/agents',
            ROOT / '.claude/templates/agents',
            ROOT / '.copilot/agents',
            ROOT / '.opencode/templates/agents',
            ROOT / '.grok/templates/agents',
        ]
        offenders = []
        for root in roots:
            for path in sorted(root.glob('*.md')):
                header = path.read_text().split('---', 2)[1]
                for scalar in plain_scalars_with_colon_space(header):
                    offenders.append(f'{path.relative_to(ROOT)}: {scalar}')
        self.assertEqual(offenders, [])

    def test_json_with_existing_local_is_backed_up(self):
        directory = self.home / '.claude'
        directory.mkdir()
        (directory / 'settings.json').write_text('{"model":"old model","custom":true}')
        (directory / 'settings.local.json').write_text('{"model":"override"}')
        (directory / 'settings.json.bak').write_text('prior backup')
        self.install('--harnesses=claude')
        self.assertEqual((directory / 'settings.json.bak').read_text(), 'prior backup')
        self.assertEqual(json.loads((directory / 'settings.json.bak.1').read_text())['custom'], True)
        self.assertEqual(json.loads((directory / 'settings.json').read_text())['model'], 'override')
        before = self.snapshot()
        self.install('--harnesses=claude')
        self.assertEqual(before, self.snapshot())

    def test_app_changes_survive_a_rerun(self):
        self.install('--harnesses=claude')
        directory = self.home / '.claude'
        live, local = directory / 'settings.json', directory / 'settings.local.json'
        settings = json.loads(live.read_text())
        settings.update(model='sonnet', fastMode=True, enabledPlugins={'name@market': True})
        settings['sandbox']['enabled'] = False
        settings['permissions']['allow'] = ['Bash(ls)']
        live.write_text(json.dumps(settings))
        result = self.install('--harnesses=claude')
        self.assertIn('Keeping settings changed in the app', result.stdout)
        self.assertEqual(json.loads(live.read_text()), settings)
        self.assertEqual(json.loads(local.read_text()), {
            'model': 'sonnet', 'fastMode': True, 'enabledPlugins': {'name@market': True},
            'sandbox': {'enabled': False}, 'permissions': {'allow': ['Bash(ls)']}})
        before = self.snapshot()
        self.install('--harnesses=claude')
        self.assertEqual(before, self.snapshot())

    def test_changed_default_still_arrives_beside_an_app_change(self):
        fixture = self.copy_repo()
        self.root = fixture
        self.install('--harnesses=claude')
        live = self.home / '.claude/settings.json'
        live.write_text(json.dumps({**json.loads(live.read_text()), 'model': 'sonnet'}))
        tracked = fixture / '.claude/settings.json'
        tracked.write_text(json.dumps({**json.loads(tracked.read_text()), 'cleanupPeriodDays': 7}))
        self.install('--harnesses=claude')
        settings = json.loads(live.read_text())
        self.assertEqual((settings['model'], settings['cleanupPeriodDays']), ('sonnet', 7))

    def test_keys_removed_in_the_app(self):
        self.install('--harnesses=claude')
        directory = self.home / '.claude'
        live, local = directory / 'settings.json', directory / 'settings.local.json'
        local.write_text('{"fastMode":true}')
        self.install('--harnesses=claude')
        settings = json.loads(live.read_text())
        del settings['fastMode'], settings['theme']
        live.write_text(json.dumps(settings))
        result = self.install('--harnesses=claude')
        self.assertEqual(json.loads(local.read_text()), {})
        self.assertNotIn('fastMode', json.loads(live.read_text()))
        self.assertEqual(json.loads(live.read_text())['theme'], 'dark')
        self.assertIn('this repo sets them again: theme\n', result.stdout)

    def test_local_edit_wins_over_an_app_change_to_the_same_key(self):
        self.install('--harnesses=claude')
        directory = self.home / '.claude'
        live = directory / 'settings.json'
        live.write_text(json.dumps({**json.loads(live.read_text()), 'model': 'app'}))
        (directory / 'settings.local.json').write_text('{"model":"local"}')
        self.install('--harnesses=claude')
        self.assertEqual(json.loads(live.read_text())['model'], 'local')

    def test_first_run_without_a_generated_copy_names_replaced_values(self):
        self.install('--harnesses=claude')
        directory = self.home / '.claude'
        (directory / 'settings.generated.json').unlink()
        live = directory / 'settings.json'
        live.write_text(json.dumps({**json.loads(live.read_text()), 'model': 'private-value'}))
        result = self.install('--harnesses=claude')
        self.assertIn('Replacing these values in ~/.claude/settings.json: model.', result.stdout)
        self.assertNotIn('private-value', result.stdout)
        self.assertEqual(json.loads((directory / 'settings.json.bak').read_text())['model'], 'private-value')

    def test_local_deny_list_without_tracked_rules_warns(self):
        directory = self.home / '.claude'
        directory.mkdir()
        (directory / 'settings.local.json').write_text('{"permissions":{"deny":["Read(./.env)"]}}')
        result = self.install('--harnesses=claude')
        warning = next(line for line in result.stdout.splitlines() if 'leaves out' in line)
        self.assertIn('Read(~/.ssh/**)', warning)
        self.assertNotIn('Read(./.env),', warning)

    def test_generated_rules_not_imported_and_local_command_wins(self):
        directory = self.home / '.claude'
        directory.mkdir()
        (directory / 'settings.local.json').write_text('{"statusLine":{"command":"custom-command"}}')
        self.install('--harnesses=claude,copilot')
        settings = json.loads((directory / 'settings.json').read_text())
        self.assertEqual(settings['statusLine']['command'], 'custom-command')
        self.assertFalse((directory / 'CLAUDE.local.md').exists())
        self.install('--harnesses=claude,copilot')
        self.assertFalse((directory / 'CLAUDE.local.md').exists())
        for source in (ROOT / '.agents/skills').glob('my-*/SKILL.md'):
            text = source.read_text()
            self.assertIn('name: ' + source.parent.name, text)
            self.assertIn('description:', text)
        for skill in ['my-build', 'my-plan', 'my-research', 'my-security', 'my-write']:
            text = (self.home / f'.agents/skills/{skill}/SKILL.md').read_text()
            self.assertIn('Unsupported:', text)
        self.assertTrue((self.home / '.agents/references/orchestration.md').is_file())
        for path in (ROOT / '.agents').rglob('*.md'):
            for ref in re.findall(r'~/\.agents/(references/[\w.-]+\.md|skills/[\w-]+/SKILL\.md)', path.read_text()):
                self.assertTrue((ROOT / '.agents' / ref).is_file(), f'{path}: {ref}')
        for tool in ['.claude', '.opencode']:
            for directory in ['agents', 'output-styles']:
                self.assertEqual(list((ROOT / tool / directory).glob('_my-*.md')), [])
        self.assertFalse((ROOT / '.claude/output-styles/my-humble-servant.md').exists())
        for role in ['implementer', 'reviewer', 'security-reviewer', 'explorer',
                     'editor', 'checker', 'drafter']:
            text = (self.home / f'.copilot/agents/_my-{role}.agent.md').read_text()
            self.assertIn('include-custom-instructions: true', text)
            self.assertIn('tools:', text)
            if role == 'drafter':
                self.assertIn('"edit"', text)
                self.assertNotIn('"execute"', text)
            elif role == 'editor':
                self.assertNotIn('"edit"', text)
                self.assertNotIn('"execute"', text)
                self.assertIn('"read"', text)
                self.assertIn('"search"', text)
            else:
                self.assertIn('"execute"', text)

    def test_help_flag(self):
        flags = ['--all', '--packages', '--viewers', '--zshrc', '--gitconfig', '--agents', '--login-shell',
                 '--antidote', '--harnesses=', '--dry-run', '-n,', '--verbose', '-v,', '--help']
        for flag in ['--help', '-h']:
            before = self.snapshot()
            result = subprocess.run(['bash', str(self.root / 'install.sh'), flag],
                                    env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('Usage:', result.stdout)
            for option in flags:
                self.assertIn(option, result.stdout)
            for option in ['--everything', '--pretty', '--agents-only', '--tools', 'universal']:
                self.assertNotIn(option, result.stdout)
            self.assertEqual(self.snapshot(), before)
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--bogus'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--help', result.stderr)

    def test_invalid_json_document_shapes(self):
        directory = self.home / '.claude'
        directory.mkdir()
        local = directory / 'settings.local.json'
        for content in ['[]', 'null', '{}\n{"model":"unexpected"}']:
            local.write_text(content)
            self.install('--harnesses=claude')
            self.assertEqual(json.loads(local.read_text()), {})
            self.assertTrue(any(p.read_text() == content for p in directory.glob('settings.local.json.bak*')))
            self.assertEqual(json.loads((directory / 'settings.json').read_text())['model'], 'opusplan')

    def test_unknown_parent_directory_link_is_not_followed(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'untouched').write_text('keep')
        (self.home / '.config').symlink_to(outside)
        self.install('--harnesses=opencode', ok=False)
        self.assertEqual(list(outside.iterdir()), [outside / 'untouched'])
        self.assertEqual((outside / 'untouched').read_text(), 'keep')

    def test_full_dry_run_respects_targets(self):
        self.env['SHELL'] = '/bin/zsh'
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run', '--harnesses=none'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertNotIn(str(self.home), result.stdout)
        self.assertNotIn('~/.claude', result.stdout)
        self.assertIn('~/.agents', result.stdout)

    def test_full_dry_run_without_zsh(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['apt-get', 'basename', 'dirname', 'jq']:
            (commands / name).symlink_to('/usr/bin/true' if name == 'apt-get' else shutil.which(name))
        self.env['PATH'] = str(commands)
        self.env['SHELL'] = '/bin/bash'
        result = subprocess.run(['/bin/bash', str(self.root / 'install.sh'), '--dry-run', '--harnesses=none'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('would update  default shell (zsh, after installation)', result.stdout)
        self.assertIn('Dry run complete.', result.stdout)
        self.assertEqual(self.snapshot(), {})

    def test_preview_without_jq(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['apt-get', 'awk', 'basename', 'cat', 'dirname', 'grep', 'readlink']:
            (commands / name).symlink_to('/usr/bin/true' if name == 'apt-get' else shutil.which(name))
        self.env['PATH'] = str(commands)
        self.env['SHELL'] = '/bin/bash'
        for grok_home in (None, str(self.home / 'custom grok')):
            with self.subTest(grok_home=grok_home):
                if grok_home:
                    self.env['GROK_HOME'] = grok_home
                result = subprocess.run(['/bin/bash', str(self.root / 'install.sh')],
                                        env=self.env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('jq is missing', result.stdout)
                self.assertIn('would create  ~/.local/share/antidote', result.stdout)
                self.assertIn('Nothing changed.', result.stdout)
                self.assertEqual(self.snapshot(), {})
        result = subprocess.run(['/bin/bash', str(self.root / 'install.sh'), '--agents'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('jq is required', result.stderr)
        self.assertEqual(self.snapshot(), {})

    def test_optional_homebrew_failures_warn(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        (commands / 'dirname').symlink_to('/usr/bin/dirname')
        brew = commands / 'brew'
        brew.write_text('#!/bin/sh\nexit 42\n')
        brew.chmod(0o755)
        self.env['PATH'] = str(commands)
        result = subprocess.run(['/bin/bash', '-c',
                                 'source "$1" --agents; select_package_manager; install_pretty_print_tools',
                                 'bash', str(ROOT / 'install.sh')], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Failed to install bat', result.stdout)
        self.assertIn('Failed to install glow', result.stdout)

    def test_required_homebrew_failure_is_fatal(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        (commands / 'dirname').symlink_to('/usr/bin/dirname')
        brew = commands / 'brew'
        brew.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\nexit 42\n')
        brew.chmod(0o755)
        calls = Path(self.tmp.name) / 'calls'
        self.env['PATH'] = str(commands)
        self.env['CALLS'] = str(calls)
        result = subprocess.run(['/bin/bash', '-c',
                                 'source "$1" --agents; select_package_manager; install_packages',
                                 'bash', str(ROOT / 'install.sh')], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('brew install failed', result.stderr)
        self.assertEqual(calls.read_text(), 'install zsh fzf git jq\n')

    def test_glow_snap_fallback_with_apt(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        (commands / 'dirname').symlink_to('/usr/bin/dirname')
        for name in ['apt-get', 'bat', 'snap']:
            (commands / name).symlink_to('/usr/bin/true')
        brew = commands / 'brew'
        brew.write_text('#!/bin/sh\nexit 42\n')
        brew.chmod(0o755)
        sudo = commands / 'sudo'
        sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n')
        sudo.chmod(0o755)
        calls = Path(self.tmp.name) / 'calls'
        self.env['PATH'] = str(commands)
        self.env['CALLS'] = str(calls)
        result = subprocess.run(['/bin/bash', '-c',
                                 'source "$1" --agents; select_package_manager; install_pretty_print_tools',
                                 'bash', str(ROOT / 'install.sh')], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls.read_text(), 'snap install glow\n')
        self.assertNotIn('[warn]', result.stdout)

    def test_runtime_and_unrelated_skills_untouched(self):
        files = {}
        for path in ['.claude/.credentials.json', '.copilot/config.json',
                     '.agents/skills/unrelated/SKILL.md', '.agents/other/content.txt']:
            target = self.home / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('placeholder runtime content')
            files[target] = target.read_bytes()
        own_skill = self.home / '.agents/skills/my-test'
        own_skill.mkdir()
        (own_skill / 'SKILL.md').write_text('custom same-name skill')
        self.install('--harnesses=claude,opencode,copilot,grok')
        for target, content in files.items():
            self.assertEqual(target.read_bytes(), content)
        self.assertEqual((self.home / '.agents/backups/skills/my-test.bak/SKILL.md').read_text(),
                         'custom same-name skill')
        self.assertTrue(own_skill.is_symlink())
        self.assertEqual(len(list((self.home / '.agents/skills').glob('my-*'))), 17)
        self.assertFalse((self.home / '.agents/skills/my-ai-toolkit').exists())
        self.assertFalse(any(p.name.endswith('.bak') for p in (self.home / '.agents/skills').iterdir()))

    def test_dry_run_legacy_directory_migration(self):
        directory = self.home / '.claude'
        directory.mkdir()
        for folder in ['skills', 'agents', 'output-styles']:
            (directory / folder).symlink_to(ROOT / '.claude' / folder)
        opencode = self.home / '.config/opencode'
        opencode.mkdir(parents=True)
        (opencode / 'agents').symlink_to(ROOT / '.opencode/agents')
        before = self.snapshot()
        self.install('--dry-run', '--harnesses=claude,opencode,copilot')
        self.assertEqual(before, self.snapshot())

    def test_repo_only_skill_is_not_installed(self):
        source = ROOT / '.agents/skills/my-ai-toolkit'
        links = [self.home / '.agents/skills/my-ai-toolkit',
                 self.home / '.claude/skills/my-ai-toolkit']
        for dest in links:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.symlink_to(source)
        self.install('--harnesses=claude')
        for dest in links:
            self.assertFalse(dest.exists())
            self.assertFalse(dest.is_symlink())
        self.assertTrue((source / 'SKILL.md').is_file())
        export = (self.home / '.agents/exports/default.md').read_text()
        self.assertNotIn('my-ai-toolkit', export)
        self.assertIn('`my-commit`', export)
        elsewhere = self.home / 'elsewhere'
        elsewhere.mkdir()
        links[0].symlink_to(elsewhere)
        self.install('--harnesses=claude')
        self.assertTrue(links[0].is_symlink())
        self.assertEqual(os.readlink(links[0]), str(elsewhere))

    def test_conflicting_claude_skill_link_backup_not_discovered(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'SKILL.md').write_text('custom same-name skill')
        directory = self.home / '.claude/skills'
        directory.mkdir(parents=True)
        (directory / 'my-test').symlink_to(outside)
        self.install('--harnesses=claude')
        backups = self.home / '.agents/backups/skills'
        backup = backups / 'my-test.bak'
        self.assertTrue(backup.is_symlink())
        self.assertEqual((backup / 'SKILL.md').read_text(), 'custom same-name skill')
        self.assertEqual((outside / 'SKILL.md').read_text(), 'custom same-name skill')
        installed = {p.name for p in (ROOT / '.agents/skills').iterdir()} - {'my-ai-toolkit'}
        for root in [directory, self.home / '.agents/skills']:
            self.assertEqual(len(list(root.iterdir())), 17)
            self.assertEqual({p.name for p in root.iterdir()}, installed)

    def test_zshrc_module_only(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--zshrc'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({p.name for p in self.home.iterdir()},
                         {'.zshrc', '.zshrc.core', '.zsh_plugins.txt'})
        self.assertTrue((self.home / '.zshrc').is_file())
        self.assertFalse((self.home / '.zshrc').is_symlink())
        self.assertIn('source "$HOME/.zshrc.core"', (self.home / '.zshrc').read_text())
        self.assertEqual((self.home / '.zshrc.core').resolve(), self.root / '.zshrc')
        self.assertEqual((self.home / '.zsh_plugins.txt').resolve(), self.root / '.zsh_plugins.txt')
        self.assertIn('Installed modules: zshrc\n', result.stdout)
        for line in (
            'Start a new zsh session to load everything.',
            'On first launch, antidote will clone all plugins (takes ~10s).',
            'Tip: ~/.zshrc is untracked — machine-specific lines (installer PATH appends, etc.) belong there.',
        ):
            self.assertIn(f'\n{line}\n', result.stdout)
        self.assertTrue(result.stdout.endswith('\nDone.\n'))
        self.assertNotIn('harnesses:', result.stdout)

    def test_git_module_only(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--gitconfig'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({p.name for p in self.home.iterdir()}, {'.gitconfig'})
        self.assertEqual((self.home / '.gitconfig').resolve(), self.root / '.gitconfig')
        self.assertFalse((self.home / '.zshrc').exists())
        self.assertFalse((self.home / '.agents').exists())
        self.assertIn('Installed modules: gitconfig\n', result.stdout)
        self.assertIn('Done.', result.stdout)
        for line in (
            'Start a new zsh session to load everything.',
            'On first launch, antidote will clone all plugins (takes ~10s).',
            'Tip: ~/.zshrc is untracked — machine-specific lines (installer PATH appends, etc.) belong there.',
        ):
            self.assertNotIn(line, result.stdout)

    def test_zshrc_and_git_modules_use_run_order(self):
        for args in (('--zshrc', '--gitconfig'), ('--gitconfig', '--zshrc')):
            with self.subTest(args=args):
                shutil.rmtree(self.home)
                self.home.mkdir()
                result = subprocess.run(['bash', str(self.root / 'install.sh'), *args],
                                        env=self.env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual({p.name for p in self.home.iterdir()},
                                 {'.zshrc', '.zshrc.core', '.zsh_plugins.txt', '.gitconfig'})
                self.assertIn('source "$HOME/.zshrc.core"', (self.home / '.zshrc').read_text())
                self.assertEqual((self.home / '.zshrc.core').resolve(), self.root / '.zshrc')
                self.assertEqual((self.home / '.zsh_plugins.txt').resolve(),
                                 self.root / '.zsh_plugins.txt')
                self.assertEqual((self.home / '.gitconfig').resolve(), self.root / '.gitconfig')
                self.assertFalse((self.home / '.agents').exists())
                self.assertIn('Installed modules: zshrc, gitconfig\n', result.stdout)

    def test_agents_module_only(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.home / '.agents').is_dir())
        self.assertFalse((self.home / '.zshrc').exists())
        self.assertIn('Installed modules: agents\n', result.stdout)
        self.assertIn('\nInstalled harnesses: claude, grok\n', result.stdout)
        self.assertTrue(result.stdout.endswith('\nDone.\n'))

    def test_agents_only_is_now_agents(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents-only', '--zshrc'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, '[error] --agents-only is now --agents\n'
                                        'Run bash install.sh --help for options.\n')
        self.assertEqual(self.snapshot(), {})

    def test_tools_requires_agents_module(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--zshrc', '--harnesses=grok'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, '[error] --harnesses requires the agents module\n'
                                        'Run bash install.sh --help for options.\n')
        self.assertEqual(self.snapshot(), {})

    def test_git_dry_run_previews_only_git(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run', '--gitconfig'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn('Would install modules: gitconfig\n', result.stdout)
        self.assertIn('Dry run complete.', result.stdout)
        self.assertNotIn('default shell', result.stdout)
        self.assertNotIn('Done', result.stdout)

    def test_shell_dry_run_without_zsh(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['apt-get', 'basename', 'dirname', 'jq']:
            (commands / name).symlink_to('/usr/bin/true' if name == 'apt-get' else shutil.which(name))
        self.env['PATH'] = str(commands)
        self.env['SHELL'] = '/bin/bash'
        result = subprocess.run(['/bin/bash', str(self.root / 'install.sh'), '--dry-run', '--login-shell'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn('would update  default shell (zsh, after installation)', result.stdout)
        self.assertIn('Would install modules: login-shell\n', result.stdout)

    def test_duplicate_git_flag_links_once(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--gitconfig', '--gitconfig'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(set(self.snapshot()), {'.gitconfig'})
        self.assertEqual(self.snapshot()['.gitconfig'][0], 'link')
        self.assertEqual((self.home / '.gitconfig').resolve(), self.root / '.gitconfig')
        self.assertFalse((self.home / '.gitconfig.bak').exists())
        self.assertIn('Installed modules: gitconfig\n', result.stdout)

    def test_full_dry_run_lists_all_modules(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn(
            'Would install modules: packages, viewers, zshrc, gitconfig, agents, login-shell, antidote\n',
            result.stdout)

    def run_installer(self, *args):
        return subprocess.run(['bash', str(self.root / 'install.sh'), *args],
                              env=self.env, capture_output=True, text=True)

    def test_bare_run_previews_all_modules(self):
        for args, apply in [((), '--all'), (('--harnesses=claude',), '--all --harnesses=claude')]:
            with self.subTest(args=args):
                result = self.run_installer(*args)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.snapshot(), {})
                self.assertIn(
                    'Would install modules: packages, viewers, zshrc, gitconfig, agents, login-shell, antidote\n',
                    result.stdout)
                self.assertTrue(result.stdout.endswith(
                    f'\nDry run complete. Nothing changed. To apply: bash install.sh {apply}\n'))

    def test_everything_selects_all_modules_for_real(self):
        result = subprocess.run(['bash', '-c',
                                 'source "$1" --all; echo "$DRY_RUN $SELECTED_MODULES"',
                                 'bash', str(self.root / 'install.sh')],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ['false', 'packages', 'viewers', 'zshrc', 'gitconfig',
                                                 'agents', 'login-shell', 'antidote'])

    def test_everything_dry_run_changes_nothing(self):
        result = self.run_installer('--all', '--dry-run', '--harnesses=grok')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn(
            'Would install modules: packages, viewers, zshrc, gitconfig, agents, login-shell, antidote\n',
            result.stdout)
        self.assertIn('To apply: bash install.sh --all --harnesses=grok\n', result.stdout)

    def test_everything_conflicts(self):
        for args in (('--all', '--gitconfig'), ('--zshrc', '--all'), ('--all', '--agents')):
            with self.subTest(args=args):
                result = self.run_installer(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn('--all cannot be combined with module flags', result.stderr)
                self.assertEqual(self.snapshot(), {})

    def test_agents_only_lists_agents_module(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Installed modules: agents\n', result.stdout)
        self.assertNotIn('Start a new zsh session to load everything.', result.stdout)
        self.assertNotIn('On first launch, antidote will clone all plugins (takes ~10s).', result.stdout)
        self.assertNotIn('Tip: ~/.zshrc is untracked', result.stdout)

    def test_antidote_dry_run(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run', '--antidote'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn('would create  ~/.local/share/antidote (antidote plugin manager)\n', result.stdout)
        self.assertIn('Would install modules: antidote\n', result.stdout)

    def test_packages_dry_run_lists_missing_packages(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['apt-get', 'basename', 'dirname']:
            (commands / name).symlink_to('/usr/bin/true' if name == 'apt-get' else shutil.which(name))
        self.env['PATH'] = str(commands)
        result = subprocess.run(['/bin/bash', str(self.root / 'install.sh'), '--dry-run', '--packages'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn('Would install modules: packages\n', result.stdout)
        self.assertIn(''.join(f'  would add     {name} (apt-get)\n' for name in ['zsh', 'fzf', 'git', 'jq']),
                      result.stdout)


if __name__ == '__main__':
    unittest.main()
