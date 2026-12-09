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
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
        self.tmp = tempfile.TemporaryDirectory(prefix="agents-install-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home with ' quotes $ and `ticks`"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in {
            'CLAUDE_CONFIG_DIR', 'COPILOT_HOME', 'XDG_CONFIG_HOME',
            'GROK_HOME', 'PI_CODING_AGENT_DIR', 'XDG_DATA_HOME'}}
        self.env['HOME'] = str(self.home)
        self.root = ROOT

    def install(self, *args, ok=True):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents-only', *args],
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

    def test_clean_and_idempotent(self):
        self.install('--tools=claude,opencode,copilot')
        self.assertEqual(len(list((self.home / '.agents/skills').iterdir())), 15)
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
        self.install('--tools=claude,opencode,copilot')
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
                                          ('.copilot/agents', '.agent.md'), ('.grok/agents', '.md'),
                                          ('.pi/agent/agents', '.md')]}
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
        self.install('--tools=claude,opencode,copilot,grok,pi')
        for link in links:
            self.assertFalse(link.is_symlink())
        self.assertEqual(edited.read_text(), 'my own role\n')
        for rel in generated:
            self.assertFalse((self.home / rel).exists(), rel)
        for path in self.home.rglob('*'):
            self.assertTrue(path.exists() or not path.is_symlink(), f'dangling: {path}')

    def test_targets_and_bad_args(self):
        for arg in ['--bogus', '--tools=', '--tools=bad', '--tools=claude,', '--tools=universal,opencode']:
            self.install(arg, ok=False)
            self.assertEqual(self.snapshot(), {})
        for tool in ['gemini', 'amp', 'codex']:
            result = self.install('--tools=claude,' + tool, ok=False)
            self.assertEqual(result.stderr, f'Unknown tool: {tool}\n')
            self.assertEqual(self.snapshot(), {})
        self.install('--tools=universal')
        self.assertTrue((self.home / '.agents/exports/default.md').exists())
        self.assertFalse((self.home / '.claude').exists())

    def test_dry_run(self):
        self.install('--dry-run')
        self.assertEqual(self.snapshot(), {})
        self.install()
        before = self.snapshot()
        self.install('--dry-run', '--tools=opencode,copilot')
        self.assertEqual(before, self.snapshot())

    def test_harness_summary(self):
        hint = 'List excluded harnesses in --tools to install them, e.g. --tools='
        for args, installed, excluded, example in [
            ((), 'Installed harnesses: claude, grok',
             'Excluded harnesses: opencode, copilot, pi', 'claude,grok,opencode'),
            (('--dry-run',), 'Would install harnesses: claude, grok',
             'Excluded harnesses: opencode, copilot, pi', 'claude,grok,opencode'),
            (('--tools=grok,opencode',), 'Installed harnesses: opencode, grok',
             'Excluded harnesses: claude, copilot, pi', 'opencode,grok,claude'),
            (('--tools=claude,opencode,copilot',),
             'Installed harnesses: claude, opencode, copilot',
             'Excluded harnesses: grok, pi', 'claude,opencode,copilot,grok'),
            (('--tools=universal',), 'Installed harnesses: none (shared layer only)',
             'Excluded harnesses: claude, opencode, copilot, grok, pi', 'claude'),
        ]:
            with self.subTest(args=args):
                output = self.install(*args).stdout
                self.assertEqual(output.count(installed + '\n'), 1)
                self.assertEqual(output.count(excluded + '\n'), 1)
                self.assertEqual(output.count(hint), 1)
                self.assertIn(hint + example + '\n', output)
        output = self.install('--tools=claude,opencode,copilot,grok,pi').stdout
        self.assertIn('Installed harnesses: claude, opencode, copilot, grok, pi', output)
        self.assertIn('Excluded harnesses: none', output)
        self.assertNotIn(hint, output)

    def test_custom_homes(self):
        for key, folder in [('CLAUDE_CONFIG_DIR', 'claude'),
                            ('COPILOT_HOME', 'copilot'), ('XDG_CONFIG_HOME', 'config')]:
            self.env[key] = str(self.home / folder)
        self.install('--tools=claude,opencode,copilot')
        for path in ['claude/CLAUDE.md', 'copilot/copilot-instructions.md',
                     'config/opencode/AGENTS.md']:
            self.assertTrue((self.home / path).is_file(), path)
        settings = json.loads((self.home / 'claude/settings.json').read_text())
        result = subprocess.run(['bash', '-c', "printf '%s' " + settings['statusLine']['command']], capture_output=True, text=True)
        self.assertEqual(result.stdout, str(self.home / 'claude/statusline.sh'))
        self.assertEqual(result.stderr, '')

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
        self.assertEqual(len(list((self.home / '.agents/skills').iterdir())), 15)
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

    def test_pi_default_and_idempotent(self):
        pi = self.home / '.pi/agent'
        self.install('--tools=pi')
        instructions = (pi / 'AGENTS.md').read_text()
        self.assertIn('Global rules', instructions)
        self.assertEqual(instructions.count('## Tone'), 1)
        self.assertIn('## Subagent review context', instructions)
        self.assertEqual(sorted(p.name for p in pi.iterdir()),
                         ['AGENTS.md', 'agents', 'extensions', 'settings.json', 'themes'])
        extension = pi / 'extensions/my-subagents.ts'
        self.assertEqual(os.readlink(extension), str(ROOT / '.pi/my-subagents.ts'))
        for name in ['my-footer', 'my-typescript-lsp']:
            self.assertEqual(os.readlink(pi / f'extensions/{name}.ts'), str(ROOT / f'.pi/{name}.ts'))
        self.assertEqual(os.readlink(pi / 'themes/my-gruvbox.json'), str(ROOT / '.pi/my-gruvbox.json'))
        self.assertEqual(json.loads((pi / 'settings.json').read_text()), {'theme': 'my-gruvbox'})
        read_tools = {'read', 'grep', 'find', 'ls'}
        for role, extra in [('implementer', {'edit', 'write', 'bash'}), ('explorer', {'bash'}),
                            ('reviewer', set()), ('security-reviewer', set()),
                            ('drafter', {'edit', 'write'}), ('editor', set()),
                            ('checker', {'bash'})]:
            name = '_my-' + role
            _, header, body = (pi / 'agents' / (name + '.md')).read_text().split('---', 2)
            metadata = dict(line.split(': ', 1) for line in header.strip().splitlines())
            self.assertEqual(metadata['name'], name)
            self.assertEqual(set(metadata['tools'].split(', ')), read_tools | extra)
            shared_body = (ROOT / '.agents/agents' / (name + '.md')).read_text().split('---', 2)[2]
            self.assertTrue(body.endswith(shared_body.lstrip('\n')))
        self.assertEqual(len(list((self.home / '.agents/skills').iterdir())), 15)
        self.assertFalse((self.home / '.pi/agent/skills').exists())
        for path in ['.claude', '.grok', '.copilot', '.config/opencode']:
            self.assertFalse((self.home / path).exists(), path)
        before = self.snapshot()
        self.install('--tools=pi')
        self.assertEqual(before, self.snapshot())
        self.install('--tools=pi', '--dry-run')
        self.assertEqual(before, self.snapshot())

    @unittest.skipUnless(shutil.which('pi'), 'Pi CLI is not installed')
    def test_pi_typescript_tools(self):
        tsc = shutil.which('tsc')
        has_tsc7 = tsc and subprocess.run([tsc, '--version'], capture_output=True, text=True).stdout.startswith('Version 7')
        calls = []

        class FakeModel(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                tools = [tool['function']['name'] for tool in body.get('tools', [])]
                results = [m['content'] for m in body['messages'] if m['role'] == 'tool']
                calls.append(tools)
                if 'ts_diagnostics' in tools and not results:
                    arguments = json.dumps({'path': 'bad.ts'})
                    delta = {'tool_calls': [{'index': 0, 'id': 'call', 'type': 'function',
                                             'function': {'name': 'ts_diagnostics', 'arguments': arguments}}]}
                    finish = 'tool_calls'
                else:
                    delta, finish = {'content': json.dumps(results) if results else 'tools=' + ','.join(tools)}, 'stop'
                events = [{'choices': [{'index': 0, 'delta': {'role': 'assistant', **delta}}]},
                          {'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}]}]
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                for event in events:
                    self.wfile.write(b'data: ' + json.dumps(event).encode() + b'\n\n')
                self.wfile.write(b'data: [DONE]\n\n')

        server = ThreadingHTTPServer(('127.0.0.1', 0), FakeModel)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.install('--tools=pi')
        (self.home / '.pi/agent/models.json').write_text(json.dumps({'providers': {'fake': {
            'baseUrl': f'http://127.0.0.1:{server.server_port}/v1', 'api': 'openai-completions',
            'apiKey': 'unused', 'models': [{'id': 'fake'}]}}}))
        project = self.home / 'project'
        project.mkdir()
        (project / 'tsconfig.json').write_text('{"compilerOptions": {"strict": true}}')
        (project / 'bad.ts').write_text('export const n: string = 1;\n')
        bare = self.home / 'bare-bin'
        bare.mkdir()
        for tool in ['pi', 'node']:
            (bare / tool).symlink_to(shutil.which(tool))

        def run(path):
            calls.clear()
            result = subprocess.run(['pi', '--offline', '--no-session', '-p', '--model', 'fake/fake', 'Check bad.ts.'],
                                    cwd=project, env={**self.env, 'PATH': path}, capture_output=True,
                                    text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

        run(str(bare))
        self.assertEqual(calls[0], ['read', 'bash', 'edit', 'write', 'subagent'])
        broken = self.home / 'broken-bin'
        broken.mkdir()
        for tool in ['pi', 'node']:
            (broken / tool).symlink_to(shutil.which(tool))
        (broken / 'tsc').write_text('#!/bin/sh\n[ "$1" = --version ] && echo "Version 7.0.0" && exit 0\nexit 1\n')
        (broken / 'tsc').chmod(0o755)
        output = run(str(broken))
        self.assertIn('language server unavailable', output)
        self.assertNotIn('No diagnostics', output)
        if has_tsc7:
            self.assertIn('TS2322', run(self.env['PATH']))

    def test_pi_theme_file(self):
        theme = json.loads((ROOT / '.pi/my-gruvbox.json').read_text())
        self.assertEqual(theme['name'], 'my-gruvbox')
        self.assertEqual(theme['appearance'], 'dark')
        self.assertEqual(len(theme['colors']), 56)  # 51 required, 5 optional
        for role, value in theme['colors'].items():
            with self.subTest(role=role):
                self.assertTrue(value in theme['vars'] or re.fullmatch(r'#[0-9a-f]{6}', value), value)
        for name, value in theme['vars'].items():
            with self.subTest(var=name):
                self.assertRegex(value, r'^#[0-9a-f]{6}$')
                self.assertIn(name, theme['colors'].values())

    def test_pi_theme_setting_keeps_user_choices(self):
        pi = self.home / '.pi/agent'
        pi.mkdir(parents=True)
        settings = pi / 'settings.json'
        for before, after in [('{"defaultModel": "x"}', {'defaultModel': 'x', 'theme': 'my-gruvbox'}),
                              ('{"theme": "dark", "defaultModel": "x"}', {'theme': 'dark', 'defaultModel': 'x'})]:
            with self.subTest(before=before):
                settings.write_text(before)
                self.install('--tools=pi')
                self.assertEqual(json.loads(settings.read_text()), after)
                self.install('--tools=pi')
                self.assertEqual(json.loads(settings.read_text()), after)
        self.assertEqual(json.loads((pi / 'settings.json.bak').read_text()), {'defaultModel': 'x'})
        settings.write_text('[1]')
        result = self.install('--tools=pi')
        self.assertEqual(settings.read_text(), '[1]')
        self.assertIn('no Pi theme selected', result.stdout)
        self.assertEqual(list(pi.glob('settings.json.tmp.*')), [])

    def test_pi_custom_home_and_local_override(self):
        pi = self.home / 'custom pi'
        self.env['PI_CODING_AGENT_DIR'] = str(pi)
        pi.mkdir()
        (pi / 'AGENTS.md').write_text('existing Pi instructions\n')
        (pi / 'AGENTS.local.md').write_text('local Pi instructions\n')
        (pi / 'auth.json').write_text('{}')
        self.install('--tools=pi')
        instructions = (pi / 'AGENTS.md').read_text()
        self.assertIn('Global rules', instructions)
        self.assertIn('local Pi instructions', instructions)
        self.assertIn('existing Pi instructions', instructions)
        self.assertEqual((pi / 'AGENTS.md.bak').read_text(), 'existing Pi instructions\n')
        self.assertEqual((pi / 'auth.json').read_text(), '{}')
        self.assertTrue((pi / 'agents/_my-reviewer.md').is_file())
        self.assertTrue((pi / 'extensions/my-subagents.ts').is_symlink())
        self.assertFalse((self.home / '.pi').exists())

    @unittest.skipUnless(shutil.which('pi'), 'Pi CLI is not installed')
    def test_pi_native_subagents(self):
        # A local fake model asks the parent to dispatch one role, then logs
        # the tools each Pi process offers. It sends no real model requests.
        requests = []

        class FakeModel(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                tools = [tool['function']['name'] for tool in body.get('tools', [])]
                results = [m['content'] for m in body['messages'] if m['role'] == 'tool']
                requests.append(tools)
                if 'subagent' in tools and not results:
                    arguments = json.dumps({'agent': self.server.role, 'task': 'List your tools.'})
                    delta = {'tool_calls': [{'index': 0, 'id': 'call', 'type': 'function',
                                             'function': {'name': 'subagent', 'arguments': arguments}}]}
                    finish = 'tool_calls'
                else:
                    text = json.dumps(results) if results else 'tools=' + ','.join(tools)
                    delta, finish = {'content': text}, 'stop'
                events = [{'choices': [{'index': 0, 'delta': {'role': 'assistant', **delta}}]},
                          {'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}]}]
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                for event in events:
                    self.wfile.write(b'data: ' + json.dumps(event).encode() + b'\n\n')
                self.wfile.write(b'data: [DONE]\n\n')

        server = ThreadingHTTPServer(('127.0.0.1', 0), FakeModel)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.install('--tools=pi')
        (self.home / '.pi/agent/models.json').write_text(json.dumps({'providers': {'fake': {
            'baseUrl': f'http://127.0.0.1:{server.server_port}/v1', 'api': 'openai-completions',
            'apiKey': 'unused', 'models': [{'id': 'fake'}]}}}))
        project = self.home / 'project'
        project.mkdir()
        read_tools = {'read', 'grep', 'find', 'ls'}
        for role, tools in [('_my-reviewer', read_tools), ('_my-drafter', read_tools | {'edit', 'write'}),
                            ('_my-implementer', read_tools | {'edit', 'write', 'bash'})]:
            with self.subTest(role=role):
                server.role = role
                requests.clear()
                result = subprocess.run(['pi', '--offline', '--no-session', '-p', '--model', 'fake/fake',
                                         'Dispatch the role.'], cwd=project, env=self.env,
                                        capture_output=True, text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(len(requests), 3)
                self.assertIn('subagent', requests[0])
                self.assertEqual(set(requests[1]), tools)
                self.assertIn('tools=' + ','.join(requests[1]), result.stdout)
        for guard in [['--no-extensions'], []]:
            with self.subTest(guard=guard):
                env = dict(self.env)
                if not guard:
                    env['DOTFILES_PI_SUBAGENT'] = '1'
                result = subprocess.run(['pi', '--offline', '--no-session', '-p', '--model', 'fake/fake',
                                         *guard, '--tools', 'read,subagent', 'List your tools.'],
                                        cwd=project, env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip(), 'tools=read')

    def test_grok_custom_home(self):
        grok = self.home / 'custom grok'
        self.env['GROK_HOME'] = str(grok)
        self.install('--tools=grok')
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
                self.install('--tools=grok')
                config = tomllib.loads((grok / 'config.toml').read_text())
                command = config['ui']['status_line']['command']
                self.assertEqual(shlex.split(command), [str(grok / 'statusline.sh')])
                payload = json.dumps({'model': {'display_name': 'safe model'}})
                result = subprocess.run(['sh', '-c', command], input=payload, env=self.env,
                                        capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, 'safe model', ''))
                before = self.snapshot()
                self.install('--tools=grok')
                self.assertEqual(before, self.snapshot())
        (grok / 'config.toml').write_text('[ui.status_line]\ntype = "builtin"\ncommand = "local command"\n')
        self.install('--tools=grok')
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text())['ui']['status_line'],
                         {'type': 'builtin', 'command': 'local command'})

    def test_grok_dry_run(self):
        self.install('--tools=grok', '--dry-run')
        self.assertEqual(self.snapshot(), {})
        self.install('--tools=grok')
        before = self.snapshot()
        self.install('--tools=grok', '--dry-run')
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
        self.install('--tools=claude,grok')
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()),
                         grok_defaults_with(tomllib.loads(config)))
        instructions = (grok / 'AGENTS.md').read_text()
        self.assertIn('existing Grok instructions', instructions)
        self.assertIn('local Grok instructions', instructions)
        self.assertEqual((grok / 'AGENTS.md.bak').read_text(), 'existing Grok instructions\n')
        for path, content in runtime.items():
            self.assertEqual(path.read_bytes(), content)
        before = self.snapshot()
        self.install('--tools=claude,grok')
        self.assertEqual(before, self.snapshot())

    def test_grok_adds_only_missing_defaults(self):
        grok = self.home / '.grok'
        grok.mkdir()
        config = 'model = "local-choice"\n[compat.claude]\nskills = false\nhooks = true\n[ui]\ntheme = "local"\n'
        (grok / 'config.toml').write_text(config)
        self.install('--tools=grok')
        expected = grok_defaults_with(tomllib.loads(config))
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()), expected)
        before = self.snapshot()
        self.install('--tools=grok')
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
        self.install('--tools=grok')
        self.assertEqual((grok / 'config.toml').read_text(), config)
        before = self.snapshot()
        self.install('--tools=grok')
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

    def test_grok_multiline_deny_insertion(self):
        grok = self.home / '.grok'
        grok.mkdir()
        config = '[permission]\nallow = ["Bash(cargo test *)"]\n[ui]\ntheme = "local"\n'
        (grok / 'config.toml').write_text(config)
        self.install('--tools=grok')
        self.assertEqual(tomllib.loads((grok / 'config.toml').read_text()),
                         grok_defaults_with(tomllib.loads(config)))
        before = self.snapshot()
        self.install('--tools=grok')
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
                self.install('--tools=grok')
                self.assertEqual((grok / 'config.toml').read_text(), config)
                before = self.snapshot()
                self.install('--tools=grok')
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
                    self.install('--tools=grok')
                    self.assertEqual(config.read_bytes(), original)
                    self.assertEqual(config.is_symlink(), linked)
                    self.assertEqual(list(grok.glob('config.toml.bak*')), [])
                    if linked:
                        self.assertEqual(external.read_bytes(), original)
                    before = self.snapshot()
                    self.install('--tools=grok')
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
                self.install('--tools=grok')
                self.assertEqual((grok / 'config.toml').read_text(), config)
                self.assertEqual(tomllib.loads(config)['compat']['claude']['agents'], True)
                before = self.snapshot()
                self.install('--tools=grok')
                self.assertEqual(before, self.snapshot())

    def test_grok_escaped_config_names_preserve_symlink(self):
        grok = self.home / '.grok'
        grok.mkdir()
        external = self.home / 'external.toml'
        original = '["\\u0063ompat".claude]\nagents = true\n'
        external.write_text(original)
        config = grok / 'config.toml'
        config.symlink_to(external)
        self.install('--tools=grok')
        self.assertTrue(config.is_symlink())
        self.assertEqual(external.read_text(), original)
        self.assertEqual(config.read_text(), original)
        self.assertEqual(list(grok.glob('config.toml.bak*')), [])
        before = self.snapshot()
        self.install('--tools=grok')
        self.assertEqual(before, self.snapshot())

    def test_grok_config_symlink_preserves_external_content(self):
        grok = self.home / '.grok'
        grok.mkdir()
        external = self.home / 'external.toml'
        original = 'model = "local-choice"\n[compat.claude]\nskills = false\n'
        external.write_text(original)
        config = grok / 'config.toml'
        config.symlink_to(external)
        self.install('--tools=grok')
        self.assertEqual(external.read_text(), original)
        self.assertFalse(config.is_symlink())
        self.assertTrue((grok / 'config.toml.bak').is_symlink())
        self.assertEqual(tomllib.loads(config.read_text())['compat']['claude'],
                         {'skills': False, 'agents': False})
        original = config.read_text().replace('agents = false', 'agents = true')
        external.write_text(original)
        config.unlink()
        config.symlink_to(external)
        self.install('--tools=grok')
        self.assertTrue(config.is_symlink())
        self.assertEqual(external.read_text(), original)

    def test_grok_unknown_directory_links_are_not_written_through(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'sentinel').write_text('untouched\n')
        grok = self.home / '.grok'
        grok.symlink_to(outside)
        result = self.install('--tools=grok', ok=False)
        self.assertIn('Refusing to write through directory symlink', result.stderr)
        self.assertEqual({p.name for p in outside.iterdir()}, {'sentinel'})
        grok.unlink()
        grok.mkdir()
        (grok / 'agents').symlink_to(outside)
        result = self.install('--tools=grok', ok=False)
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
                self.install('--tools=claude,grok')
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
        self.install('--tools=claude,opencode,copilot')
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
        self.install('--tools=claude,opencode,copilot')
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
        fixture = Path(self.tmp.name) / 'repo'
        fixture.mkdir()
        shutil.copytree(ROOT / 'install', fixture / 'install')
        for folder in ['.agents', '.opencode/templates', '.claude/templates', '.copilot']:
            shutil.copytree(ROOT / folder, fixture / folder)
        for path in ['install.sh', '.claude/settings.json', '.claude/statusline.sh', '.opencode/opencode.json']:
            target = fixture / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, target)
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
        self.install('--tools=claude,opencode,copilot')
        self.assertEqual((self.home / '.claude/skills/synced/runtime.txt').read_text(), 'runtime skill')
        for path in ['.claude/agents', '.claude/output-styles', '.config/opencode/agents']:
            self.assertEqual((self.home / path / 'custom.md').read_text(), 'custom runtime')
        self.assertEqual((fixture / '.claude/skills/synced/runtime.txt').read_text(), 'runtime skill')
        before = self.snapshot()
        self.install('--tools=claude,opencode,copilot')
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

        self.install('--tools=universal', ok=False)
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

        self.install('--tools=claude', ok=False)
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
                self.install('--tools=claude', ok=False)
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
        self.install('--tools=opencode')
        self.assertEqual(json.loads(local.read_text())['instructions'],
                         ['extra.md', '~/.agents/personas/my-humble-servant.md'])
        config = json.loads((directory / 'opencode.json').read_text())
        self.assertEqual(config['model'], 'keep')
        self.assertEqual(config['permission']['read']['custom'], 'allow')
        self.assertFalse((self.home / '.claude').exists())
        before = self.snapshot()
        self.install('--tools=opencode')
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
        self.install('--tools=copilot')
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
        self.install('--tools=universal')
        self.assertTrue(references.is_symlink())
        self.assertEqual(os.readlink(references), str(ROOT / '.agents/references'))
        self.assertTrue((references / 'orchestration.md').is_file())
        self.assertEqual((self.home / '.agents/references.bak/orchestration.md').read_text(), 'custom\n')
        before = self.snapshot()
        self.install('--tools=universal')
        self.assertEqual(before, self.snapshot())

    def test_harness_agent_metadata(self):
        self.install('--tools=claude,opencode,copilot,grok')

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
            ROOT / '.pi/templates/agents',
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
        self.install('--tools=claude')
        self.assertEqual((directory / 'settings.json.bak').read_text(), 'prior backup')
        self.assertEqual(json.loads((directory / 'settings.json.bak.1').read_text())['custom'], True)
        self.assertEqual(json.loads((directory / 'settings.json').read_text())['model'], 'override')
        before = self.snapshot()
        self.install('--tools=claude')
        self.assertEqual(before, self.snapshot())

    def test_generated_rules_not_imported_and_local_command_wins(self):
        directory = self.home / '.claude'
        directory.mkdir()
        (directory / 'settings.local.json').write_text('{"statusLine":{"command":"custom-command"}}')
        self.install('--tools=claude,copilot')
        settings = json.loads((directory / 'settings.json').read_text())
        self.assertEqual(settings['statusLine']['command'], 'custom-command')
        self.assertFalse((directory / 'CLAUDE.local.md').exists())
        self.install('--tools=claude,copilot')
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
        flags = ['--everything', '--packages', '--pretty', '--zshrc', '--git', '--agents', '--shell',
                 '--antidote', '--agents-only', '--tools=', '--dry-run', '--help']
        for flag in ['--help', '-h']:
            before = self.snapshot()
            result = subprocess.run(['bash', str(self.root / 'install.sh'), flag],
                                    env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('Usage:', result.stdout)
            for option in flags:
                self.assertIn(option, result.stdout)
            self.assertEqual(self.snapshot(), before)
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--bogus'],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--help', result.stderr)

    def test_invalid_json_document_shapes(self):
        directory = self.home / '.claude'
        directory.mkdir()
        local = directory / 'settings.local.json'
        for content in ['[]', 'null', '{}\n{"model":"unexpected"}']:
            local.write_text(content)
            self.install('--tools=claude')
            self.assertEqual(json.loads(local.read_text()), {})
            self.assertTrue(any(p.read_text() == content for p in directory.glob('settings.local.json.bak*')))
            self.assertEqual(json.loads((directory / 'settings.json').read_text())['model'], 'opusplan')

    def test_unknown_parent_directory_link_is_not_followed(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'untouched').write_text('keep')
        (self.home / '.config').symlink_to(outside)
        self.install('--tools=opencode', ok=False)
        self.assertEqual(list(outside.iterdir()), [outside / 'untouched'])
        self.assertEqual((outside / 'untouched').read_text(), 'keep')

    def test_full_dry_run_respects_targets(self):
        self.env['SHELL'] = '/bin/zsh'
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run', '--tools=universal'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertNotIn(str(self.home / '.claude'), result.stdout)
        self.assertIn(str(self.home / '.agents'), result.stdout)

    def test_full_dry_run_without_zsh(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['apt-get', 'basename', 'dirname', 'jq']:
            (commands / name).symlink_to('/usr/bin/true' if name == 'apt-get' else shutil.which(name))
        self.env['PATH'] = str(commands)
        self.env['SHELL'] = '/bin/bash'
        result = subprocess.run(['/bin/bash', str(self.root / 'install.sh'), '--dry-run', '--tools=universal'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Changing default shell to zsh', result.stdout)
        self.assertIn('Dry run complete.', result.stdout)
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
                                 'source "$1" --agents-only; select_package_manager; install_pretty_print_tools',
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
                                 'source "$1" --agents-only; select_package_manager; install_packages',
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
                                 'source "$1" --agents-only; select_package_manager; install_pretty_print_tools',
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
        self.install('--tools=claude,opencode,copilot,grok')
        for target, content in files.items():
            self.assertEqual(target.read_bytes(), content)
        self.assertEqual((self.home / '.agents/backups/skills/my-test.bak/SKILL.md').read_text(),
                         'custom same-name skill')
        self.assertTrue(own_skill.is_symlink())
        self.assertEqual(len(list((self.home / '.agents/skills').glob('my-*'))), 15)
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
        self.install('--dry-run', '--tools=claude,opencode,copilot')
        self.assertEqual(before, self.snapshot())

    def test_repo_only_skill_is_not_installed(self):
        source = ROOT / '.agents/skills/my-ai-toolkit'
        links = [self.home / '.agents/skills/my-ai-toolkit',
                 self.home / '.claude/skills/my-ai-toolkit']
        for dest in links:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.symlink_to(source)
        self.install('--tools=claude')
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
        self.install('--tools=claude')
        self.assertTrue(links[0].is_symlink())
        self.assertEqual(os.readlink(links[0]), str(elsewhere))

    def test_conflicting_claude_skill_link_backup_not_discovered(self):
        outside = self.home / 'outside'
        outside.mkdir()
        (outside / 'SKILL.md').write_text('custom same-name skill')
        directory = self.home / '.claude/skills'
        directory.mkdir(parents=True)
        (directory / 'my-test').symlink_to(outside)
        self.install('--tools=claude')
        backups = self.home / '.agents/backups/skills'
        backup = backups / 'my-test.bak'
        self.assertTrue(backup.is_symlink())
        self.assertEqual((backup / 'SKILL.md').read_text(), 'custom same-name skill')
        self.assertEqual((outside / 'SKILL.md').read_text(), 'custom same-name skill')
        installed = {p.name for p in (ROOT / '.agents/skills').iterdir()} - {'my-ai-toolkit'}
        for root in [directory, self.home / '.agents/skills']:
            self.assertEqual(len(list(root.iterdir())), 15)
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
            self.assertIn(line, result.stdout)
        self.assertIn('Done.', result.stdout)
        self.assertNotIn('Done! Agent configuration installed.', result.stdout)

    def test_git_module_only(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--git'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({p.name for p in self.home.iterdir()}, {'.gitconfig'})
        self.assertEqual((self.home / '.gitconfig').resolve(), self.root / '.gitconfig')
        self.assertFalse((self.home / '.zshrc').exists())
        self.assertFalse((self.home / '.agents').exists())
        self.assertIn('Installed modules: git\n', result.stdout)
        self.assertIn('Done.', result.stdout)
        for line in (
            'Start a new zsh session to load everything.',
            'On first launch, antidote will clone all plugins (takes ~10s).',
            'Tip: ~/.zshrc is untracked — machine-specific lines (installer PATH appends, etc.) belong there.',
        ):
            self.assertNotIn(line, result.stdout)

    def test_zshrc_and_git_modules_use_run_order(self):
        for args in (('--zshrc', '--git'), ('--git', '--zshrc')):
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
                self.assertIn('Installed modules: zshrc, git\n', result.stdout)

    def test_agents_module_only(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.home / '.agents').is_dir())
        self.assertFalse((self.home / '.zshrc').exists())
        self.assertIn('Installed modules: agents\n', result.stdout)
        self.assertIn('Done! Agent configuration installed.', result.stdout)

    def test_agents_only_rejects_other_modules(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents-only', '--zshrc'],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr, '--agents-only cannot be combined with other module flags\n')
        self.assertEqual(self.snapshot(), {})

    def test_tools_requires_agents_module(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--zshrc', '--tools=grok'],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr, '--tools requires the agents module\n')
        self.assertEqual(self.snapshot(), {})

    def test_git_dry_run_previews_only_git(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run', '--git'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn('Would install modules: git\n', result.stdout)
        self.assertIn('Dry run complete.', result.stdout)
        self.assertNotIn('Changing default shell to zsh', result.stdout)
        self.assertNotIn('Done', result.stdout)

    def test_shell_dry_run_without_zsh(self):
        commands = Path(self.tmp.name) / 'commands'
        commands.mkdir()
        for name in ['apt-get', 'basename', 'dirname', 'jq']:
            (commands / name).symlink_to('/usr/bin/true' if name == 'apt-get' else shutil.which(name))
        self.env['PATH'] = str(commands)
        self.env['SHELL'] = '/bin/bash'
        result = subprocess.run(['/bin/bash', str(self.root / 'install.sh'), '--dry-run', '--shell'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn('Changing default shell to zsh', result.stdout)
        self.assertIn('Would install modules: shell\n', result.stdout)

    def test_duplicate_git_flag_links_once(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--git', '--git'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(set(self.snapshot()), {'.gitconfig'})
        self.assertEqual(self.snapshot()['.gitconfig'][0], 'link')
        self.assertEqual((self.home / '.gitconfig').resolve(), self.root / '.gitconfig')
        self.assertFalse((self.home / '.gitconfig.bak').exists())
        self.assertIn('Installed modules: git\n', result.stdout)

    def test_full_dry_run_lists_all_modules(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--dry-run'],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn(
            'Would install modules: packages, pretty, zshrc, git, agents, shell, antidote\n',
            result.stdout)

    def run_installer(self, *args):
        return subprocess.run(['bash', str(self.root / 'install.sh'), *args],
                              env=self.env, capture_output=True, text=True)

    def test_bare_run_previews_all_modules(self):
        for args in ((), ('--tools=claude',)):
            with self.subTest(args=args):
                result = self.run_installer(*args)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.snapshot(), {})
                self.assertIn(
                    'Would install modules: packages, pretty, zshrc, git, agents, shell, antidote\n',
                    result.stdout)
                self.assertIn('Nothing changed. Re-run with --everything', result.stdout)

    def test_everything_selects_all_modules_for_real(self):
        result = subprocess.run(['bash', '-c',
                                 'source "$1" --everything; echo "$DRY_RUN $RUN_PACKAGES $RUN_PRETTY '
                                 '$RUN_ZSHRC $RUN_GIT $RUN_AGENTS $RUN_SHELL $RUN_ANTIDOTE"',
                                 'bash', str(self.root / 'install.sh')],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ['false'] + ['true'] * 7)

    def test_everything_dry_run_changes_nothing(self):
        result = self.run_installer('--everything', '--dry-run', '--tools=grok')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertIn(
            'Would install modules: packages, pretty, zshrc, git, agents, shell, antidote\n',
            result.stdout)
        self.assertNotIn('Nothing changed. Re-run', result.stdout)

    def test_everything_conflicts(self):
        for args in (('--everything', '--git'), ('--zshrc', '--everything'),
                     ('--everything', '--agents-only')):
            with self.subTest(args=args):
                result = self.run_installer(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('--everything cannot be combined', result.stderr)
                self.assertEqual(self.snapshot(), {})

    def test_agents_only_lists_agents_module(self):
        result = subprocess.run(['bash', str(self.root / 'install.sh'), '--agents-only'],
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
        self.assertIn('Installing antidote plugin manager', result.stdout)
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
        self.assertIn('Installing: zsh fzf git jq', result.stdout)


if __name__ == '__main__':
    unittest.main()
