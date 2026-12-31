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

# The real issue query gives no pull request state, so neither does this one.
FAKE_GH = r'''#!/bin/bash
[[ ! -f "$FAKE/gh-fails" ]] || { echo 'gh: offline' >&2; exit 1; }
case "$1 $2" in
  'issue view') printf '%s' "$FAKE_LINKED" | jq -r "${@: -1}" ;;
  'pr view')
    if [[ "$*" == *body* ]]; then jq --arg url "$3" '.[$url]' <<< "$FAKE_PRS"
    else
      [[ ! -f "$FAKE/merged-at" ]] || FAKE_PR_MERGED_AT="$(cat "$FAKE/merged-at")"
      printf '{"state":"%s","mergedAt":"%s"}' "$FAKE_PR_STATE" "$FAKE_PR_MERGED_AT"
    fi ;;
  'pr list')
    state=open
    [[ "$*" != *'--state all'* ]] || state=all
    jq --arg head "$6" --arg state "$state" \
      '.[$head] // [] | map(select($state == "all" or .state == "OPEN"))' <<< "$FAKE_BRANCHES" ;;
  'repo clone')
    ls -l "/proc/$$/fd" >> "$FAKE/clone.fds"
    [[ ! -f "$FAKE/slow-clone" ]] || sleep 1
    git clone -q "$FAKE/../origin.git" "$4" || exit 1
    git -C "$4" config remote.origin.url "https://github.com/$3.git"
    git -C "$4" config "url.$FAKE/../origin.git.insteadOf" "https://github.com/$3.git" ;;
  *) exit 9 ;;
esac
'''


@unittest.skipUnless(sys.platform.startswith('linux'), 'the issue runner runs only on Linux')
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
        for name, body in [('claude', FAKE_CLAUDE), ('gh', FAKE_GH)]:
            (self.path / 'bin' / name).write_text(body)
            (self.path / 'bin' / name).chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'GIT_'))}
        self.env.update({
            'PATH': f"{self.path / 'bin'}:{os.environ['PATH']}", 'HOME': str(self.path),
            'CLAUDE_BIN': str(self.path / 'bin/claude'), 'CLAUDE_SESSIONS_DIR': str(self.sessions),
            'CLAUDE_WORKSPACE_DIR': str(self.path / 'work'), 'FAKE': str(self.fake),
            'FAKE_PR_STATE': 'OPEN', 'FAKE_PR_MERGED_AT': BEFORE, 'FAKE_BRANCHES': '{}',
            'GIT_RETRY_SECONDS': '0',
            'FAKE_PRS': json.dumps({PR: {'state': 'OPEN', 'body': 'Unrelated, see #7.'}}),
            'FAKE_LINKED': json.dumps({'closedByPullRequestsReferences': [{'number': 8, 'url': PR}]}),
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

    def reply(self, number=1, raw=None, exit_code=0, script=None, **fields):
        result = {'type': 'result', 'is_error': False, 'stop_reason': 'end_turn', 'result': 'Done.', **fields}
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

    def call(self, number, kind):
        return (self.fake / f'{number}.{kind}').read_text()

    def add_worktree(self):
        worktree = self.path / 'widget-7'
        self.git('-C', str(self.base), 'worktree', 'add', '-q', str(worktree))
        return worktree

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

    def test_open_linked_pull_request_is_done(self):
        self.reply(result='Route: my-build')
        out = self.fresh('--instructions', 'Keep it small').stdout
        self.assertIn('STATUS=COMPLETED REPO=acme/widget ISSUE=#7', out)
        self.assertIn(f'PR_URL={PR}', out)
        self.assertIn('Route: my-build', out)
        saved = self.saved()
        self.assertEqual((saved['status'], saved['repo'], saved['issue'], saved['pr_url']),
                         ('completed', 'acme/widget', 7, PR))
        args = self.call(1, 'args').splitlines()
        self.assertEqual(args[args.index('--model') + 1], 'opus')
        self.assertEqual(args[args.index('--effort') + 1], 'high')
        self.assertEqual(args[args.index('--session-id') + 1], saved['session_id'])
        self.assertEqual(args[args.index('--output-format') + 1], 'json')
        self.assertIn('--dangerously-skip-permissions', args)
        self.assertEqual(json.loads(args[args.index('--settings') + 1]),
                         {'env': {'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS': '0'}})
        self.assertEqual(self.call(1, 'subagent'), 'sonnet')
        prompt = self.call(1, 'prompt')
        self.assertTrue(prompt.startswith(f'/my-pickup-ticket {URL}\n'))
        for text in ['Driver instructions:\nKeep it small', 'Unattended run: no user can answer questions.',
                     'OPEN_QUESTIONS:', 'Never merge the pull request.', 'issue #7 once']:
            self.assertIn(text, prompt)

    def test_no_open_pull_request_is_stopped(self):
        cases = [('MERGED', self.env['FAKE_LINKED'], False), ('CLOSED', self.env['FAKE_LINKED'], False),
                 ('OPEN', '{"closedByPullRequestsReferences":[]}', False),
                 ('OPEN', self.env['FAKE_LINKED'], True)]
        for number, (state, linked, offline) in enumerate(cases, 1):
            with self.subTest(state=state, linked=linked, offline=offline):
                self.env.update(FAKE_PR_STATE=state, FAKE_LINKED=linked)
                if offline:
                    (self.fake / 'gh-fails').touch()
                self.reply(number, result=f'Opened {PR}')
                out = self.fresh(code=20).stdout
                self.assertIn('STATUS=STOPPED', out)
                self.assertIn(f'Opened {PR}', out)
                self.assertEqual(self.saved()['status'], 'stopped')

    def test_background_wait_limit_comes_from_the_environment(self):
        self.env['CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS'] = '5000'
        self.reply()
        self.fresh()
        args = self.call(1, 'args').splitlines()
        self.assertEqual(json.loads(args[args.index('--settings') + 1]),
                         {'env': {'CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS': '5000'}})

    def test_the_worktree_branch_finds_an_unlinked_pull_request(self):
        parent = 'https://github.com/acme/widget/pull/6'
        worktree = self.add_worktree()
        self.env['FAKE_LINKED'] = '{"closedByPullRequestsReferences":[]}'
        self.env['FAKE_BRANCHES'] = json.dumps({'widget-7': [
            {'url': 'https://github.com/acme/widget/pull/5', 'isCrossRepository': True, 'state': 'OPEN'},
            {'url': PR, 'isCrossRepository': False, 'state': 'OPEN'}]})
        self.meta.write_text(json.dumps({'session_id': 'old', 'repo': 'acme/widget', 'issue': 7,
                                         'worktree': str(worktree)}))
        self.reply(result=f'Stacked on {parent}.')
        self.assertIn(f'PR_URL={PR}', self.resume().stdout)
        saved = self.saved()
        self.assertEqual((saved['status'], saved['pr_url']), ('completed', PR))

    def test_a_reported_pull_request_must_claim_the_issue(self):
        self.env['FAKE_LINKED'] = '{"closedByPullRequestsReferences":[]}'
        parent = 'https://github.com/acme/widget/pull/6'
        cases = [('Closes #7.', 'OPEN', True), ('Closes #9, closes #7', 'OPEN', True),
                 ('Part of #7.', 'OPEN', True), ('Fixes acme/widget#7', 'OPEN', True),
                 (f'Resolves {URL}', 'OPEN', True), ('Closes #7.', 'MERGED', False),
                 ('Closes #70.', 'OPEN', False), ('Follow-up: #7.', 'OPEN', False),
                 ('Closes other/repo#7', 'OPEN', False), (None, 'OPEN', False)]
        for number, (body, state, found) in enumerate(cases, 1):
            with self.subTest(body=body, state=state):
                self.env['FAKE_PRS'] = json.dumps({
                    parent: {'state': 'OPEN', 'body': 'Closes #3. #7 follows.'},
                    PR: {'state': state, 'body': body, 'mergedAt': BEFORE}})
                self.reply(number, result=f'Opened [the PR]({PR}), stacked on {parent}.')
                out = self.fresh(code=0 if found else 20).stdout
                self.assertEqual(f'PR_URL={PR}' in out, found)
                self.assertNotIn(f'PR_URL={parent}', out)

    def test_no_pull_request_needed_is_done(self):
        unlinked = '{"closedByPullRequestsReferences":[]}'
        cases = [('NO_PULL_REQUEST: already fixed', False), ('## NO_PULL_REQUEST: x', False),
                 ('> **NO_PULL_REQUEST:** x', False), ('- `NO_PULL_REQUEST:` x', False),
                 ('NO_PULL_REQUEST: x', True)]
        for number, (line, offline) in enumerate(cases, 1):
            with self.subTest(line=line, offline=offline):
                self.env['FAKE_LINKED'] = unlinked
                if offline:
                    (self.fake / 'gh-fails').touch()
                self.meta.write_text(json.dumps({'pr_url': PR}))
                self.reply(number, result=f'Checked.\n\n{line}')
                out = self.fresh().stdout
                self.assertIn('STATUS=COMPLETED', out)
                self.assertNotIn('PR_URL', out)
                self.assertIn(line, out)
                saved = self.saved()
                self.assertEqual((saved['status'], saved['note']), ('completed', 'No pull request needed'))
                self.assertNotIn('pr_url', saved)

    def test_no_pull_request_line_yields_to_a_pull_request_or_a_question(self):
        self.reply(1, result='NO_PULL_REQUEST: x')
        self.assertIn(f'PR_URL={PR}', self.fresh().stdout)
        self.assertEqual(self.saved()['pr_url'], PR)
        self.env['FAKE_LINKED'] = '{"closedByPullRequestsReferences":[]}'
        self.reply(2, result='NO_PULL_REQUEST: x\n\nOPEN_QUESTIONS:\n1. Which?')
        self.assertIn('STATUS=NEEDS_INPUT', self.fresh(code=20).stdout)

    def test_no_pull_request_mention_is_stopped(self):
        self.env['FAKE_LINKED'] = '{"closedByPullRequestsReferences":[]}'
        for number, text in enumerate(['I did not print NO_PULL_REQUEST: here.', 'NO_PULL_REQUEST'], 1):
            with self.subTest(text):
                self.reply(number, result=text)
                self.assertIn('STATUS=STOPPED', self.fresh(code=20).stdout)

    def test_classification(self):
        limit = "You've hit your 5-hour limit · resets 12:30pm"
        cases = [
            ('rate limit', dict(is_error=True, api_error_status=429, result=limit, exit_code=1),
             42, 'paused_usage_limit', limit),
            ('rate limit before marker', dict(api_error_status=429, result='OPEN_QUESTIONS:'),
             42, 'paused_usage_limit', 'RATE_LIMIT'),
            ('is_error', dict(is_error=True, result='API Error: 500'), 1, 'error', 'API Error: 500'),
            ('exit code', dict(exit_code=3), 1, 'error', 'STATUS=ERROR'),
            ('empty', dict(raw=''), 1, 'error', 'STATUS=ERROR'),
            ('not JSON', dict(raw='No conversation found'), 1, 'error', 'No conversation found'),
            ('wrong JSON', dict(raw='[]'), 1, 'error', 'STATUS=ERROR'),
            ('prose about limits', dict(result='Handles rate_limit_error and refusal. See CRITICAL_BLOCKER.'),
             0, 'completed', 'STATUS=COMPLETED'),
        ]
        for number, (name, fields, code, status, text) in enumerate(cases, 1):
            with self.subTest(name):
                self.reply(number, **fields)
                self.assertIn(text, self.fresh(code=code).stdout)
                self.assertEqual(self.saved()['status'], status)
                if code == 42:
                    self.assertEqual(self.saved()['note'], fields['result'])

    def test_marker_forms(self):
        for number, line in enumerate(['OPEN_QUESTIONS:', '## OPEN_QUESTIONS:', '**OPEN_QUESTIONS:**',
                                       '> **CRITICAL_BLOCKER:** x', '  OPEN_QUESTIONS'], 1):
            with self.subTest(line):
                self.reply(number, result=f'Résumé 🎯\n\n{line}\n1. Which?')
                self.fresh(code=20)
                self.assertEqual(self.saved()['status'], 'needs_input')
                self.assertEqual((self.sessions / 'acme--widget-7-questions.md').read_text(),
                                 f'{line.strip()}\n1. Which?\n')

    def test_question_round_trip(self):
        worktree = self.add_worktree()
        questions = 'OPEN_QUESTIONS:\n' + '\n'.join(
            f'{n}. Question {n}?\n   Options: A) x B) y\n   Recommended: A' for n in range(1, 200))
        self.reply(result=f'Found things.\n\n{questions}')
        self.meta.write_text(json.dumps({'worktree': str(worktree), 'branch': 'issue-7', 'post_merge': True}))
        out = self.fresh(code=20).stdout
        self.assertIn('STATUS=NEEDS_INPUT', out)
        self.assertTrue(out.endswith(questions + '\n'))
        self.assertNotIn('Found things.', out)
        asked = self.saved()
        self.assertEqual((asked['status'], asked['worktree']), ('needs_input', str(worktree)))
        self.assertEqual(Path(asked['questions_file']).read_text(), questions + '\n')
        self.assertNotIn('post_merge', asked)

        self.meta.write_text(json.dumps({**asked, 'post_merge': True}))
        self.reply(2)
        answers = self.path / 'answers.txt'
        answers.write_text('1: A\n2: B, but keep `x`.\n')
        self.resume('--answers-file', str(answers), '--instructions', 'Hurry')
        self.assertTrue(self.call(2, 'prompt').startswith(
            f'Continue the /my-pickup-ticket run for {URL}.\n\n'
            'These answer your open questions: 1: A\n2: B, but keep `x`. '
            'Finish the plan, then continue the route.\n\nDriver instructions:\nHurry\n\n'
            'Unattended run: no user can answer questions.\n'))
        args = self.call(2, 'args').splitlines()
        self.assertEqual(args[args.index('--resume') + 1], asked['session_id'])
        self.assertNotIn('--session-id', args)
        self.assertEqual(self.call(2, 'cwd').strip(), str(worktree))
        done = self.saved()
        self.assertEqual((done['status'], done['session_id'], done['worktree'], done['branch']),
                         ('completed', asked['session_id'], str(worktree), 'issue-7'))
        self.assertNotIn('questions_file', done)
        self.assertNotIn('post_merge', done)

    def test_refusal_retries_once_on_fable_with_the_fresh_prompt(self):
        questions = self.sessions / 'old-questions.md'
        questions.write_text('OPEN_QUESTIONS:\n1. Which color?\n')
        self.meta.write_text(json.dumps({
            'repo': 'acme/widget', 'issue': 7, 'session_id': 'old', 'model': 'claude-opus-5-6',
            'effort': 'medium', 'questions_file': str(questions)}))
        self.reply(1, is_error=True, stop_reason='refusal', result='', exit_code=1)
        self.reply(2)
        self.resume('--answers', '1: red')
        args = self.call(2, 'args').splitlines()
        self.assertEqual(args[args.index('--model') + 1], 'fable')
        self.assertEqual(args[args.index('--effort') + 1], 'medium')
        prompt = self.call(2, 'prompt')
        self.assertTrue(prompt.startswith(f'/my-pickup-ticket {URL}\n'))
        self.assertIn('1. Which color?', prompt)
        self.assertIn('The user answered: 1: red', prompt)
        saved = self.saved()
        self.assertEqual((saved['status'], saved['model']), ('completed', 'fable'))
        self.assertEqual(args[args.index('--session-id') + 1], saved['session_id'])
        self.assertEqual(len(list(self.sessions.glob('*-run.json'))), 2)

    def test_refusal_without_a_retry_is_an_error(self):
        self.reply(1, stop_reason='refusal')
        self.fresh('--model', 'sonnet', code=1)
        self.assertFalse((self.fake / '2.args').exists())
        self.reply(2, stop_reason='refusal')
        self.reply(3, stop_reason='refusal')
        self.fresh(code=1)
        self.assertEqual(self.saved()['status'], 'error')
        self.assertFalse((self.fake / '4.args').exists())

    def test_worktree_comes_from_the_transcript(self):
        worktree = self.add_worktree()
        (worktree / 'src').mkdir()
        self.reply(script=f'''
          sid=$(grep -A1 -x -e --session-id "$FAKE/1.args" | tail -1)
          mkdir -p "$HOME/.claude/projects/p"
          printf '{{"cwd":"%s"}}\\n' '{self.base}' '{worktree}/src' '{self.base}' > "$HOME/.claude/projects/p/$sid.jsonl"
          printf '{{"cw' >> "$HOME/.claude/projects/p/$sid.jsonl"
        ''')
        self.fresh()
        self.assertEqual(self.saved()['worktree'], str(worktree))

    def test_legacy_metadata_resumes_in_place(self):
        self.meta = self.sessions / 'widget-7.json'
        self.meta.write_text(json.dumps({
            'repo': 'acme/widget', 'issue_number': 7, 'session_id': 'old',
            'worktree': str(self.path / 'gone'), 'phase': 'phase2'}))
        self.reply()
        self.resume()
        saved = self.saved()
        self.assertEqual((saved['status'], saved['phase'], saved['session_id'], saved['worktree']),
                         ('completed', 'phase2', 'old', str(self.path / 'gone')))
        self.assertEqual(self.call(1, 'cwd').strip(), str(self.base))
        self.assertFalse((self.sessions / 'acme--widget-7.json').exists())

    def test_logs_of_earlier_runs_stay(self):
        for number in [1, 2]:
            self.reply(number, result=f'run {number}')
            self.fresh()
        logs = sorted(self.sessions.glob('acme--widget-7-*-run.json'))
        self.assertEqual([json.loads(log.read_text())['result'] for log in logs], ['run 1', 'run 2'])
        self.assertEqual(self.saved()['run_log'], str(logs[1]))

    def test_lock_rejects_a_second_run(self):
        with open(self.sessions / 'acme--widget-7.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn('Another run holds the lock', self.fresh(code=1).stderr)
        self.assertFalse(self.meta.exists())

    def test_termination_stops_claude_and_updates_the_status(self):
        self.reply(script='echo $$ > "$FAKE/pid.tmp"; mv "$FAKE/pid.tmp" "$FAKE/pid"; exec sleep 30')
        process = subprocess.Popen(['bash', str(RUNNER), '--repo', 'acme/widget', '--issue', '7'],
                                   env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 15
        while not (self.fake / 'pid').exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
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

    def test_a_fresh_run_drops_the_pull_request_of_an_earlier_run(self):
        worktree = self.add_worktree()
        old = {'session_id': 'old', 'repo': 'acme/widget', 'issue': 7, 'pr_url': PR,
               'worktree': str(worktree)}
        seen = f'cp "{self.meta}" "$FAKE/during"'
        self.meta.write_text(json.dumps(old))
        self.reply(1, exit_code=3, script=seen)
        self.fresh(code=1)
        during = json.loads((self.fake / 'during').read_text())
        self.assertEqual((during.get('pr_url'), during['worktree']), (None, str(worktree)))
        self.assertNotIn('pr_url', self.saved())

        self.meta.write_text(json.dumps(old))
        self.reply(2, exit_code=3, script=seen)
        self.resume(code=1)
        self.assertEqual(json.loads((self.fake / 'during').read_text())['pr_url'], PR)
        self.assertEqual(self.saved()['pr_url'], PR)

        self.env['FAKE_LINKED'] = UNLINKED
        self.reply(3)
        self.resume(code=20)
        self.assertNotIn('pr_url', self.saved())

    def test_a_linked_pull_request_merged_during_the_run_is_done(self):
        self.env['FAKE_PR_STATE'] = 'MERGED'
        self.reply(script='date -u +%Y-%m-%dT%H:%M:%SZ > "$FAKE/merged-at"; sleep 1.1')
        self.assertIn(f'PR_URL={PR}', self.fresh().stdout)
        self.assertEqual(self.saved()['note'], f'PR: {PR}')

    def test_a_merge_while_the_checkout_is_prepared_counts(self):
        self.env['FAKE_PR_STATE'] = 'MERGED'
        (self.path / 'bin/git').write_text(f'''#!/bin/bash
if [[ " $* " == *" fetch "* ]]; then
  now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "$now" > "$FAKE/merged-at"
  while [[ "$(date -u +%Y-%m-%dT%H:%M:%SZ)" == "$now" ]]; do sleep 0.05; done
fi
exec {shutil.which('git')} "$@"
''')
        (self.path / 'bin/git').chmod(0o755)
        self.reply()
        self.assertIn(f'PR_URL={PR}', self.fresh().stdout)

    def test_a_branch_pull_request_merged_during_the_run_is_done(self):
        worktree = self.add_worktree()
        self.env['FAKE_LINKED'] = UNLINKED
        other = 'https://github.com/acme/widget/pull/9'
        merged = {'url': PR, 'isCrossRepository': False, 'state': 'MERGED', 'mergedAt': AFTER}
        cases = [([merged], PR),
                 ([merged, {'url': other, 'isCrossRepository': False, 'state': 'OPEN'}], other),
                 ([{**merged, 'mergedAt': BEFORE}], None),
                 ([{**merged, 'state': 'CLOSED', 'mergedAt': None}], None),
                 ([{**merged, 'isCrossRepository': True}], None)]
        for number, (pulls, found) in enumerate(cases, 1):
            with self.subTest(pulls=pulls):
                self.env['FAKE_BRANCHES'] = json.dumps({'widget-7': pulls})
                self.meta.write_text(json.dumps({'session_id': 'old', 'repo': 'acme/widget',
                                                 'issue': 7, 'worktree': str(worktree)}))
                self.reply(number)
                out = self.resume(code=0 if found else 20).stdout
                self.assertEqual(self.saved().get('pr_url'), found, out)

    def test_an_open_linked_pull_request_wins_over_a_merged_one(self):
        merged = 'https://github.com/acme/widget/pull/6'
        self.env['FAKE_LINKED'] = json.dumps({'closedByPullRequestsReferences': [
            {'url': merged}, {'url': PR}]})
        (self.path / 'bin/gh').write_text(FAKE_GH.replace('  \'pr view\')\n', f'''  'pr view')
    [[ "$3" != {merged} ]] || {{ echo '{{"state":"MERGED","mergedAt":"{AFTER}"}}'; exit; }}
'''))
        self.reply()
        self.assertIn(f'PR_URL={PR}', self.fresh().stdout)

    def test_a_reported_pull_request_merged_during_the_run_is_done(self):
        self.env['FAKE_LINKED'] = UNLINKED
        other = 'https://github.com/acme/widget/pull/9'
        merged = {'state': 'MERGED', 'body': 'Closes #7.', 'mergedAt': AFTER}
        cases = [({PR: merged}, PR),
                 ({PR: merged, other: {'state': 'OPEN', 'body': 'Closes #7.'}}, other),
                 ({PR: {**merged, 'body': 'Unrelated.'}}, None)]
        for number, (pulls, found) in enumerate(cases, 1):
            with self.subTest(pulls=pulls):
                self.env['FAKE_PRS'] = json.dumps(pulls)
                self.reply(number, result=' '.join(['Opened', *pulls]))
                out = self.fresh(code=0 if found else 20).stdout
                self.assertEqual(self.saved().get('pr_url'), found, out)

    def test_a_fetch_retries_on_a_lock(self):
        (self.path / 'bin/git').write_text(f'''#!/bin/bash
if [[ " $* " == *" fetch "* && -f "$FAKE/locked" ]]; then
  rm "$FAKE/locked"; echo "error: cannot lock ref 'x'" >&2; exit 1
fi
exec {shutil.which('git')} "$@"
''')
        (self.path / 'bin/git').chmod(0o755)
        (self.fake / 'locked').touch()
        link = self.path / 'runner-link'
        link.symlink_to(RUNNER)
        tip = self.push()
        self.reply()
        out = self.start(runner=link).communicate(timeout=30)[0]
        self.assertNotIn('Warning', out)
        self.assertEqual(self.head(), tip)

    def test_a_lasting_fetch_failure_is_a_warning_with_the_error(self):
        self.push()
        (self.base / '.git/refs/remotes/origin/main.lock').touch()
        self.reply()
        self.assertRegex(self.fresh().stderr,
                         r'Warning: cannot fetch acme/widget: error: cannot lock ref')

    def test_a_folder_that_is_not_a_clone_of_the_repo_stops_the_run(self):
        def check():
            result = self.fresh(code=1)
            self.assertIn(f'{self.base} is not a clone of acme/widget', result.stdout + result.stderr)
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
            self.reply(number, script='ls -l "/proc/$$/fd" >> "$FAKE/claude.fds"')
        processes = [self.start('7'), self.start('9')]
        for process in processes:
            out = process.communicate(timeout=30)[0]
            self.assertEqual(process.returncode, 0, out)
        clone_fds = (self.fake / 'clone.fds').read_text()
        self.assertEqual(clone_fds.count('total '), 1)
        self.assertNotIn('.lock', clone_fds)
        self.assertNotIn('.lock', (self.fake / 'claude.fds').read_text())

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

    def test_a_run_without_an_issue_asks_for_one(self):
        self.assertIn('Give --issue. For a job without a ticket, create an issue first with gh issue create.',
                      self.run_runner('--repo', 'acme/widget', code=1).stderr)

    def test_invalid_usage_fails_before_claude(self):
        bad = self.sessions / 'bad.json'
        bad.write_text('')
        no_session = self.sessions / 'no-session.json'
        no_session.write_text('{"repo":"acme/widget","issue":7}')
        for args in [[], ['--repo', 'acme/widget'], ['--repo', 'acme/widget', '--issue', ''],
                     ['--repo', 'widget', '--issue', '7'], ['--repo', 'acme/widget', '--issue', '7x'],
                     ['--repo', 'acme/widget', '--issue', '7', '--answers', 'A'], ['--nope'],
                     ['--issue'], ['--resume', str(self.meta)], ['--resume', str(bad)],
                     ['--resume', str(no_session)], ['--resume', str(no_session), '--answers-file', str(bad)]]:
            with self.subTest(args):
                self.assertNotEqual(self.run_runner(*args, code=1).stderr, '')
        self.assertEqual(list(self.fake.iterdir()), [])
        self.assertIn('--answers', self.run_runner('--help').stdout)


if __name__ == '__main__':
    unittest.main()
