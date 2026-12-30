"""Run the post-merge script against a fake gh, a bare origin, a clone, and temporary metas."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / '.claude/post-merge.sh'
REPO_URL = 'https://github.com/acme/widget'
PR_URL = f'{REPO_URL}/pull/8'
OLD = '2020-01-01T00:00:00Z'

# Every call that is not a known read goes to the log.
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
state_file = Path(os.environ['FAKE']) / 'github.json'
state = json.loads(state_file.read_text())
line = ' '.join(args)
if any(line.startswith(prefix) for prefix in state['fail']):
    sys.exit('gh: offline')

def option(name):
    return args[args.index(name) + 1] if name in args else None

def reply(value):
    if option('--jq'):
        subprocess.run(['jq', '-r', option('--jq')], input=json.dumps(value), text=True, check=True)
    else:
        print(json.dumps(value))

def change():
    with open(Path(os.environ['FAKE']) / 'changes.log', 'a') as log:
        log.write(line + '\n')
    state_file.write_text(json.dumps(state))

if args[:2] == ['pr', 'view']:
    reply(state['prs'][args[2]])
elif args[:2] == ['pr', 'list']:
    head, wanted = option('--head'), option('--state').upper()
    reply([pr for pr in state['prs'].values()
           if (head is None or pr['headRefName'] == head)
           and (pr['state'] == wanted or (wanted == 'CLOSED' and pr['state'] == 'MERGED'))])
elif args[:2] == ['api', 'repos/acme/widget']:
    reply({'default_branch': state['default']})
elif args[:2] == ['api', 'graphql']:
    fields = dict(value.split('=', 1) for flag, value in zip(args, args[1:]) if flag in ('-f', '-F'))
    issue = state['issues'].get(fields['issue'])
    if issue is None or (fields['owner'], fields['name']) != ('acme', 'widget'):
        sys.exit('gh: Could not resolve to an Issue')
    nodes = [] if issue['state'] == 'OPEN' else [{'closer': issue.get('closer')}]
    reply({'data': {'repository': {'issue': {'state': issue['state'], 'timelineItems': {'nodes': nodes}}}}})
elif args[:2] == ['issue', 'reopen']:
    state['issues'][args[2]]['state'] = 'OPEN'
    change()
elif args[:2] == ['pr', 'edit']:
    state['prs'][args[2]]['baseRefName'] = option('--base')
    change()
else:
    change()
    sys.exit(9)
'''


class PostMergeTests(unittest.TestCase):
    default = 'main'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='post-merge-')
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.sessions, self.fake, self.work = (self.tmp / name for name in ('sessions', 'fake', 'work'))
        self.scratch, self.origin = self.tmp / 'scratch', self.tmp / 'origin.git'
        self.base, self.seed = self.work / 'widget', self.tmp / 'seed'
        for folder in (self.sessions, self.fake, self.work, self.scratch, self.tmp / 'bin'):
            folder.mkdir()
        (self.tmp / 'bin/gh').write_text(FAKE_GH)
        (self.tmp / 'bin/gh').chmod(0o755)
        self.env = {
            'PATH': f'{self.tmp / "bin"}:{os.environ["PATH"]}', 'HOME': str(self.tmp), 'FAKE': str(self.fake),
            'TMPDIR': str(self.scratch), 'CLAUDE_SESSIONS_DIR': str(self.sessions),
            'CLAUDE_WORKSPACE_DIR': str(self.work), 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
            **{f'GIT_{who}_{key}': value for who in ('AUTHOR', 'COMMITTER')
               for key, value in (('NAME', 'test'), ('EMAIL', 'test@example.invalid'))},
        }
        self.git('init', '-q', '--bare', '-b', self.default, str(self.origin), cwd=self.tmp)
        self.git('clone', '-q', str(self.origin), str(self.seed), cwd=self.tmp)
        (self.seed / '.gitignore').write_text('.env\nlocal.properties\nbuild/\n.claude/worktrees/\n')
        (self.seed / 'app.txt').write_text('one\n')
        self.git('add', '.', cwd=self.seed)
        self.git('commit', '-qm', 'init', cwd=self.seed)
        self.git('push', '-q', 'origin', f'HEAD:{self.default}', cwd=self.seed)
        self.git('clone', '-q', str(self.origin), str(self.base), cwd=self.tmp)
        self.git('config', 'remote.origin.url', f'{REPO_URL}.git')
        self.git('config', f'url.{self.origin}.insteadOf', f'{REPO_URL}.git')
        self.github = {'default': self.default, 'fail': [], 'prs': {}, 'issues': {}}

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.base, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, folder, name, text):
        (folder / name).write_text(text)
        self.git('add', '.', cwd=folder)
        self.git('commit', '-qm', name, cwd=folder)
        return self.git('rev-parse', 'HEAD', cwd=folder)

    def add_pr(self, number, head, oid, **fields):
        self.github['prs'][str(number)] = {
            'number': number, 'state': 'OPEN', 'mergedAt': None, 'url': f'{REPO_URL}/pull/{number}',
            'body': '', 'headRefName': head, 'headRefOid': oid, 'baseRefName': self.default,
            'isCrossRepository': False, 'closingIssuesReferences': [], **fields}

    def issue(self, number, state='CLOSED', closer=8):
        if isinstance(closer, int):
            closer = {'__typename': 'PullRequest', 'number': closer}
        self.github['issues'][str(number)] = {'state': state, 'closer': closer}

    def link(self, *numbers):
        return [{'number': n, 'url': f'{REPO_URL}/issues/{n}'} for n in numbers]

    def merged_pr(self, worktree=True, **fields):
        """Push a branch as pull request 8, squash it into the default branch, and keep it locally."""
        self.branch = 'worktree-issue-7'
        self.path = self.base / '.claude/worktrees/issue-7'
        self.git('worktree', 'add', '-q', '--no-track', '-b', self.branch, str(self.path), f'origin/{self.default}')
        self.head = self.commit(self.path, 'feature.txt', 'work\n')
        self.git('push', '-q', 'origin', f'HEAD:{self.branch}', 'HEAD:refs/pull/8/head', cwd=self.path)
        if not worktree:
            self.git('worktree', 'remove', str(self.path))
        self.advance('feature.txt', 'work\n')
        self.add_pr(8, self.branch, self.head, **{
            'state': 'MERGED', 'mergedAt': OLD, 'body': 'Closes #7',
            'closingIssuesReferences': self.link(7), **fields})
        self.issue(7)

    def advance(self, name, text):
        self.commit(self.seed, name, text)
        self.git('push', '-q', 'origin', f'HEAD:{self.default}', cwd=self.seed)

    def open_pr(self, number, name, text, **fields):
        """Push a pull request that branches from the first commit of the default branch."""
        first = self.git('rev-list', '--max-parents=0', 'HEAD', cwd=self.seed)
        self.git('checkout', '-q', '-B', f'pr-{number}', first, cwd=self.seed)
        oid = self.commit(self.seed, name, text)
        self.git('push', '-q', 'origin', f'HEAD:refs/pull/{number}/head', cwd=self.seed)
        self.git('checkout', '-q', self.default, cwd=self.seed)
        self.add_pr(number, f'pr-{number}', oid, **fields)

    def meta(self, name='acme--widget-7.json', **fields):
        path = self.sessions / name
        saved = {'repo': 'acme/widget', 'issue': 7, 'session_id': 'abc', 'status': 'completed',
                 'note': f'PR: {PR_URL}', 'pr_url': PR_URL, 'model': 'opus', **fields}
        path.write_text(json.dumps({k: v for k, v in saved.items() if v is not None}))
        return path

    def run_script(self, *args, code=0, script=SCRIPT, cwd=None):
        (self.fake / 'github.json').write_text(json.dumps(self.github))
        remote = self.git('for-each-ref', cwd=self.origin)
        result = subprocess.run(['bash', str(script), *args], env=self.env, cwd=cwd or self.tmp,
                                capture_output=True, text=True, timeout=60)
        self.github = json.loads((self.fake / 'github.json').read_text())
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(self.git('for-each-ref', cwd=self.origin), remote)
        for call in self.changes():
            self.assertRegex(call, r'^(issue reopen|pr edit) ')
        self.assertEqual(list(self.scratch.iterdir()), [])
        return result

    def post_merge(self, *args, code=0, **options):
        result = self.run_script('--repo', 'acme/widget', '--pr', '8', *args, code=code, **options)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[-1], 'RESULT=OK' if code == 0 else 'RESULT=NEEDS_PARENT', result.stdout)
        return lines

    def changes(self):
        log = self.fake / 'changes.log'
        return log.read_text().splitlines() if log.exists() else []

    def branches(self):
        return self.git('branch', '--format=%(refname:short)').split()

    def anomalies(self, lines):
        return [line for line in lines if line.startswith('ANOMALY')]

    def assert_kept(self, lines, reason):
        self.assertIn(f'ANOMALY   kept {self.path}: {reason}', lines)
        self.assertTrue(self.path.exists())
        self.assertIn(self.branch, self.branches())

    def snapshot(self):
        return {str(path.relative_to(self.tmp)):
                (hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else 'folder', path.stat().st_mode)
                for folder in (self.base, self.sessions, self.origin)
                for path in [folder, *folder.rglob('*')]}

    def test_cleans_up_a_merged_pull_request(self):
        for number, default in enumerate(('main', 'master')):
            with self.subTest(default):
                if number:
                    self.default = default
                    self.setUp()
                self.check_clean_run()

    def check_clean_run(self):
        self.merged_pr()
        meta = self.meta(custom='kept', worktree=str(self.path))
        link = self.tmp / 'post-merge.sh'
        link.symlink_to(SCRIPT)
        lines = self.post_merge(script=link)
        self.assertEqual(lines, [
            f'PR        acme/widget#8 merged into {self.default} (worktree-issue-7)',
            f'removed       {self.path}',
            'meta      acme--widget-7.json merged',
            'issue     #7 closed',
            'RESULT=OK'])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.branches(), [self.default])
        saved = json.loads(meta.read_text())
        self.assertEqual((saved['status'], saved['note'], saved['pr_url'], saved['custom'], saved['session_id']),
                         ('merged', f'Merged {PR_URL}', PR_URL, 'kept', 'abc'))
        self.assertRegex(saved['updated_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(self.git('rev-parse', f'origin/{self.default}'),
                         self.git('rev-parse', 'HEAD', cwd=self.seed))

        before = meta.read_text()
        self.assertNotIn('meta ', '\n'.join(self.post_merge()))
        self.assertEqual(meta.read_text(), before)
        self.assertEqual(self.changes(), [])

    def test_keeps_local_work(self):
        def dirty():
            (self.path / 'half.txt').write_text('not committed\n')

        def unmerged():
            self.commit(self.path, 'later.txt', 'after the merge\n')

        def ignored():
            (self.path / '.env').write_text('KEY=only-here\n')

        for number, (work, reason) in enumerate((
                (dirty, 'uncommitted files'), (unmerged, 'no merged pull request for its last commit'),
                (ignored, 'ignored file exists only here: .env'))):
            with self.subTest(reason):
                if number:
                    self.setUp()
                self.merged_pr()
                work()
                self.assert_kept(self.post_merge(code=10), reason)

    def test_keeps_a_worktree_that_a_process_runs_in(self):
        self.merged_pr()
        self.assert_kept(self.post_merge(code=10, cwd=self.path), 'a process runs there')

    def test_keeps_a_worktree_that_a_running_session_names(self):
        self.merged_pr()
        other = self.meta('acme--widget-9.json', issue=9, status='running', pr_url=None, worktree=str(self.path))
        before = other.read_text()
        self.assert_kept(self.post_merge(code=10), 'a running session uses it')
        self.assertEqual(other.read_text(), before)

    def test_writes_no_meta_of_a_live_run(self):
        for number, status in enumerate(('running', 'completed')):
            with self.subTest(status):
                if number:
                    self.setUp()
                self.merged_pr()
                meta = self.meta(status=status)
                before = meta.read_text()
                with (self.sessions / 'acme--widget-7.lock').open('w') as lock:
                    if status == 'completed':
                        fcntl.flock(lock, fcntl.LOCK_EX)
                    for args in (['--dry-run'], []):
                        lines = self.post_merge(*args, code=10)
                        reason = 'its session is running' if status == 'running' else 'a run holds its lock'
                        self.assertIn(f'ANOMALY   meta acme--widget-7.json not written, {reason}', lines)
                        self.assert_kept(lines, reason)
                self.assertEqual(meta.read_text(), before)

    def test_marks_only_the_metas_of_this_pull_request(self):
        self.merged_pr()
        no_url = self.meta(pr_url=None)
        second = self.meta('acme--widget-7-second.json', repo='ACME/Widget', pr_url=PR_URL, issue=99)
        others = [
            self.meta('acme--widget-3.json', issue=3, pr_url=None),
            self.meta('acme--widget-4.json', pr_url=f'{REPO_URL}/pull/80'),
            self.meta('other--widget-7.json', repo='other/widget'),
            self.meta('acme--widget-5.json', status='merged', note='by hand'),
        ]
        (self.sessions / 'acme--widget-6.json').write_text('{broken')
        (self.sessions / 'empty.json').write_text('')
        before = [path.read_text() for path in others]
        self.post_merge()
        self.assertEqual([json.loads(path.read_text())['status'] for path in (no_url, second)], ['merged'] * 2)
        self.assertEqual([path.read_text() for path in others], before)

    def test_deletes_a_branch_without_a_worktree_when_the_pull_request_has_its_tip(self):
        self.merged_pr(worktree=False)
        lines = self.post_merge()
        self.assertIn('removed       branch worktree-issue-7', lines)
        self.assertEqual(self.branches(), ['main'])

    def test_keeps_a_branch_that_has_more_than_the_pull_request(self):
        self.merged_pr()
        self.commit(self.path, 'later.txt', 'after the merge\n')
        self.git('worktree', 'remove', str(self.path))
        lines = self.post_merge(code=10)
        self.assertIn('ANOMALY   kept branch worktree-issue-7: its tip is not in the pull request', lines)
        self.assertIn('worktree-issue-7', self.branches())

    def test_keeps_the_branch_of_the_main_checkout(self):
        self.merged_pr(worktree=False)
        self.git('switch', '-q', self.branch)
        lines = self.post_merge(code=10)
        self.assertIn('ANOMALY   kept branch worktree-issue-7: the main checkout is on it', lines)
        self.assertIn(self.branch, self.branches())

    def test_a_fork_or_a_default_named_head_touches_no_local_branch(self):
        self.merged_pr(isCrossRepository=True)
        self.open_pr(9, 'other.txt', 'x\n', baseRefName=self.branch)
        self.post_merge()
        self.assertTrue(self.path.exists())
        self.assertIn(self.branch, self.branches())
        self.github['prs']['8'].update(isCrossRepository=False, headRefName='main')
        self.git('switch', '-q', '--detach')
        self.post_merge()
        self.assertIn('main', self.branches())
        self.assertEqual(self.changes(), [])

    def test_reports_an_issue_that_is_still_open(self):
        self.merged_pr()
        self.issue(7, 'OPEN')
        lines = self.post_merge(code=10)
        self.assertEqual(self.anomalies(lines),
                         ['ANOMALY   issue #7 is still open, but the pull request closes it'])

    def test_reopens_an_issue_that_this_pull_request_closed_by_mistake(self):
        commit = {'__typename': 'Commit', 'associatedPullRequests': {'nodes': [{'number': 8}]}}
        for number, closer in enumerate((8, commit)):
            with self.subTest(closer=closer):
                if number:
                    self.setUp()
                    (self.fake / 'changes.log').unlink(missing_ok=True)
                self.merged_pr(body='Closes #7\nDoes not close #9.', closingIssuesReferences=self.link(7, 9))
                self.issue(9, closer=closer)
                lines = self.post_merge()
                self.assertIn('issue     #9 reopened, the pull request says that it stays open', lines)
                [call] = [line for line in (self.fake / 'changes.log').read_text().split('\n') if line]
                self.assertTrue(call.startswith('issue reopen 9 -R acme/widget --comment '), call)
                self.assertIn('#8', call)
                self.assertIn('issue     #9 open, as the pull request says', self.post_merge())
                self.assertEqual(len(self.changes()), 1)

    def test_leaves_an_issue_that_something_else_closed(self):
        self.merged_pr(body='Closes #7\nLeaves #9 and #10 open.')
        self.issue(9, closer=None)
        self.issue(10, closer=80)
        lines = self.post_merge()
        for number in (9, 10):
            self.assertIn(f'issue     #{number} closed, not by this pull request', lines)
        self.assertEqual(self.changes(), [])

    def test_a_body_that_contradicts_itself_is_an_anomaly(self):
        self.merged_pr(body='Closes #7. Does not close #7.')
        lines = self.post_merge(code=10)
        self.assertEqual(self.anomalies(lines), [
            'ANOMALY   issue #7: the pull request says both that it closes it and that it stays open'])
        self.assertEqual(self.changes(), [])

    def test_a_failed_reopen_or_issue_query_is_an_anomaly(self):
        self.merged_pr(body='Closes #7. Closes #404. Does not close #9.')
        self.issue(9)
        self.github['fail'] = ['issue reopen']
        self.open_pr(11, 'new.txt', 'x\n')
        lines = self.post_merge(code=10)
        self.assertEqual(self.anomalies(lines), [
            'ANOMALY   issue #404: cannot read it', 'ANOMALY   issue #9: cannot reopen it'])
        self.assertIn('merge     #11 CLEAN', lines)

    def test_reads_the_body_phrases(self):
        body = '\n'.join([
            'This does not close #2.', "Doesn't auto-close #7.", 'It does **not** yet close #8.',
            'Leaves #9 and #10 open, fixes #11.', '#12 stays open.', 'It does not regress and closes #13.',
            'One part of #84 that stays open. Closes #84.', 'The text `Closes #15` is code.',
            'Closes other/repo#18.'])
        self.merged_pr(body=body, closingIssuesReferences=[
            {'number': 19, 'url': 'https://github.com/other/repo/issues/19'}])
        kept_open, closed = (2, 7, 8, 9, 10, 12), (11, 13, 84)
        for number in kept_open:
            self.issue(number, 'OPEN')
        for number in closed:
            self.issue(number)
        lines = self.post_merge()
        self.assertEqual(sorted(line for line in lines if line.startswith('issue ')), sorted(
            [f'issue     #{n} open, as the pull request says' for n in kept_open]
            + [f'issue     #{n} closed' for n in closed]))

    def test_reopens_only_what_the_body_clearly_keeps_open(self):
        closed = 'issue     #7 closed'
        nine = 'issue     #9 open, as the pull request says'
        wrapped = 'issue     #109 would reopen, the pull request says that it stays open'
        both = 'ANOMALY   issue #7: the pull request says both that it closes it and that it stays open'
        self.merged_pr(closingIssuesReferences=self.link(7))
        self.issue(9, 'OPEN')
        self.issue(109)
        for body, expected in (
                ('Device check: not done\n\nCloses #7', [closed]),
                ('Device check: not done\r\n\r\nCloses #7', [closed]),
                ('Device check: not done - Closes #7', [closed]),
                ('## Not tested\n\nFixes #7', [closed]),
                ('I did not run it\nCloses #7', [closed]),
                ('I did not run it\r\nCloses #7', [closed]),
                ('Tests: not run\nfixes #7', [closed]),
                ('Closes #7\n#9 stays open', [closed, nine]),
                ('Closes #7\r\n#9 stays open', [closed, nine]),
                ('* Closes #7\n* #9 remains open', [closed, nine]),
                ('other/repo#7 stays open', [closed]),
                ('Closes #7 and #9 stays open.', [both, nine]),
                ('Closes #7, #9 stays open', [both, nine]),
                ('This does not\nclose #109.', [closed, wrapped]),
                ('This does not close\n#109.', [closed, wrapped]),
                ('This does not\r\nclose #109.', [closed, wrapped]),
                ("It doesn't yet\n  close #109.", [closed, wrapped])):
            with self.subTest(body=body):
                self.github['prs']['8']['body'] = body
                lines = self.post_merge('--dry-run', code=10 if both in expected else 0)
                self.assertEqual(sorted(line for line in lines if line.startswith(('issue ', 'ANOMALY'))),
                                 sorted(expected))

    def test_locks_a_meta_with_the_lock_of_its_issue(self):
        self.merged_pr()
        metas = [self.meta(), self.meta('acme--widget-7-second.json'), self.meta('old-name.json', issue=None)]
        before = [path.read_text() for path in metas]
        with (self.sessions / 'acme--widget-7.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for args in (['--dry-run'], []):
                lines = self.post_merge(*args, code=10)
                self.assertEqual([line for line in self.anomalies(lines) if ' meta ' in line], [
                    f'ANOMALY   meta {name} not written, a run holds its lock'
                    for name in ('acme--widget-7-second.json', 'acme--widget-7.json')])
        self.assertEqual([path.read_text() for path in metas[:2]], before[:2])

    def test_marks_two_metas_of_one_issue(self):
        self.merged_pr()
        metas = [self.meta(), self.meta('acme--widget-7-second.json')]
        self.post_merge()
        self.assertEqual([json.loads(path.read_text())['status'] for path in metas], ['merged'] * 2)
        self.assertEqual([path.name for path in self.sessions.glob('*.lock')], ['acme--widget-7.lock'])

    def test_checks_each_open_pull_request_and_retargets_a_stacked_one(self):
        self.merged_pr()
        self.advance('app.txt', 'main side\n')
        self.open_pr(10, 'new.txt', 'x\n', baseRefName='worktree-issue-7')
        self.open_pr(11, 'app.txt', 'other side\n')
        self.open_pr(12, 'more.txt', 'x\n', baseRefName='worktree-issue-7', isCrossRepository=True)
        lines = self.post_merge(code=10)
        self.assertEqual([line for line in lines if line.startswith(('stacked', 'merge'))], [
            'stacked   #10 base worktree-issue-7 -> main',
            'merge     #10 CLEAN', 'merge     #11 CONFLICT app.txt', 'merge     #12 CLEAN'])
        self.assertEqual(self.anomalies(lines), [])
        self.assertEqual(self.changes(), ['pr edit 10 -R acme/widget --base main'])

    def test_a_missing_commit_is_an_anomaly_and_not_a_conflict(self):
        self.merged_pr()
        self.add_pr(11, 'gone', '0123456789' * 4)
        lines = self.post_merge(code=10)
        self.assertIn('ANOMALY   merge #11: a commit is missing', lines)
        self.assertNotIn('CONFLICT', '\n'.join(lines))

    def test_failed_gh_calls_are_anomalies_and_the_rest_still_runs(self):
        self.merged_pr()
        meta = self.meta()
        self.open_pr(10, 'new.txt', 'x\n', baseRefName='worktree-issue-7')
        self.github['fail'] = ['pr edit']
        lines = self.post_merge(code=10)
        self.assertEqual(self.anomalies(lines), ['ANOMALY   stacked #10: cannot change its base'])
        self.assertIn('merge     #10 CLEAN', lines)
        self.github['fail'] = ['pr list']
        meta.write_text(meta.read_text().replace('"merged"', '"completed"'))
        lines = self.post_merge(code=10)
        self.assertIn('ANOMALY   cannot list the open pull requests', lines)
        self.assertIn('issue     #7 closed', lines)
        self.assertIn('meta      acme--widget-7.json merged', lines)

    def test_a_failed_clean_is_an_anomaly(self):
        self.merged_pr()
        self.github['fail'] = ['pr list --state merged']
        lines = self.post_merge(code=10)
        self.assertIn('ANOMALY   cannot remove the worktree, clean.sh ended with 1', lines)
        self.assertTrue(self.path.exists())

    def test_a_merge_into_another_branch_is_an_anomaly(self):
        self.merged_pr(baseRefName='release')
        lines = self.post_merge(code=10)
        self.assertIn('ANOMALY   merged into release, not into main', lines)

    def test_waits_until_github_has_closed_the_issues(self):
        (self.tmp / 'bin/sleep').write_text('#!/bin/sh\necho "$1" > "$FAKE/slept"\n')
        (self.tmp / 'bin/sleep').chmod(0o755)
        self.merged_pr(mergedAt=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 10)))
        self.post_merge()
        self.assertTrue(10 <= int((self.fake / 'slept').read_text()) <= 20)

    def test_refuses_wrong_input_and_changes_nothing(self):
        self.merged_pr()
        self.meta()

        def refused(*args):
            before = self.snapshot()
            result = self.run_script(*args, code=1)
            self.assertNotIn('RESULT=', result.stdout)
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.changes(), [])
            return result.stderr

        good = ['--repo', 'acme/widget', '--pr', '8']
        for args in ([], good[:2], ['--repo', 'acme', '--pr', '8'], [*good[:3], '8;id'], [*good, '--force'],
                     ['--repo', 'acme/gadget', '--pr', '8']):
            refused(*args)
        for url in ('https://github.com/other/widget.git', 'https://gitlab.com/acme/widget.git',
                    'https://github.com.example.com/acme/widget', 'https://example.com/@github.com/acme/widget',
                    'https://github.com/acme/widget-2', str(self.origin)):
            with self.subTest(url=url):
                self.git('config', 'remote.origin.url', url)
                self.assertIn('is not a clone of acme/widget', refused(*good))
        self.git('config', 'remote.origin.url', f'{REPO_URL}.git')
        for state in ('OPEN', 'CLOSED'):
            self.github['prs']['8']['state'] = state
            self.assertIn('is not merged', refused(*good))
        self.github['fail'] = ['pr view']
        refused(*good)

    def test_accepts_the_usual_github_remote_urls(self):
        self.merged_pr()
        for url in ('git@github.com:ACME/Widget.git', 'ssh://git@github.com/acme/widget',
                    'https://github.com/Acme/widget/', 'https://someone@github.com/acme/widget.git'):
            with self.subTest(url=url):
                self.git('config', 'remote.origin.url', url)
                self.git('config', '--add', f'url.{self.origin}.insteadOf', url)
                self.post_merge('--dry-run')

    def everything_to_do(self):
        self.merged_pr(body='Closes #7. Does not close #9.')
        self.meta()
        self.issue(9)
        self.advance('app.txt', 'main side\n')
        self.open_pr(10, 'new.txt', 'x\n', baseRefName='worktree-issue-7')
        self.open_pr(11, 'app.txt', 'other side\n')
        (self.path / 'local.properties').write_text('token=do-not-print\n')

    def test_dry_run_changes_nothing(self):
        self.everything_to_do()
        before = self.snapshot()
        lines = self.post_merge('--dry-run', code=10)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.changes(), [])
        self.assertEqual(lines[1:-1], [
            f'would save    {self.base / "local.properties"}',
            f'would remove  {self.path}',
            'meta      acme--widget-7.json would become merged',
            'issue     #7 closed',
            'issue     #9 would reopen, the pull request says that it stays open',
            'stacked   #10 would change base worktree-issue-7 -> main',
            'merge     #10 CLEAN',
            'merge     #11 CONFLICT app.txt'])

        result = self.post_merge(code=10)
        self.assertEqual(result[1:3], [f'saved         {self.base / "local.properties"}',
                                       f'removed       {self.path}'])
        self.assertNotIn('do-not-print', '\n'.join(result))

    def test_dry_run_reads_new_commits_without_a_fetch_into_the_clone(self):
        self.merged_pr(worktree=False)
        self.advance('app.txt', 'main side\n')
        self.open_pr(11, 'app.txt', 'other side\n')
        before = self.snapshot()
        lines = self.post_merge('--dry-run', code=10)
        self.assertIn('would remove  branch worktree-issue-7', lines)
        self.assertIn('merge     #11 CONFLICT app.txt', lines)
        self.assertEqual(self.snapshot(), before)

    def test_saved_local_properties_are_not_an_anomaly(self):
        self.merged_pr()
        (self.path / 'local.properties').write_text('sdk.dir=/opt/sdk\n')
        lines = self.post_merge()
        self.assertIn(f'saved         {self.base / "local.properties"}', lines)
        self.assertIn(f'removed       {self.path}', lines)
        self.assertFalse(self.path.exists())


if __name__ == '__main__':
    unittest.main()
