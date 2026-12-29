"""Lint the agent docs: schemas, glossary tokens, anchors, links, and duplication."""
import difflib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / '.agents'
FENCE = re.compile(r'^```.*?^```', re.M | re.S)
ANCHOR = re.compile(r'<a id="([^"]+)"></a>')
LINK = re.compile(r'\]\(([^)\s]+)\)')
LABEL = re.compile(r'\b([A-Z][A-Za-z]+)(?=\s*[=(])')
SHINGLE = 8


def rel(path, docs=DOCS):
    return Path(path).resolve().relative_to(Path(docs).resolve().parent)


def terms_path(docs=DOCS):
    return Path(docs) / 'references/terms.md'


def after_frontmatter(path):
    text = path.read_text()
    if text.startswith('---\n'):
        return text.split('\n---\n', 1)[1]
    return text


def frontmatter(path):
    text = path.read_text()
    if not text.startswith('---\n'):
        return ''
    return text.split('\n---\n', 1)[0]


def body(path):
    return FENCE.sub('', after_frontmatter(path))


def prose(path):
    return re.sub(r'`[^`\n]+`', '', body(path))


def frontmatter_keys(path):
    text = frontmatter(path)
    return re.findall(r'^([a-z][\w-]*):', text, re.M) if text else []


def headings(path, level='##'):
    return re.findall(rf'^{level} (.+?)\s*$', body(path), re.M)


def slug(heading):
    return re.sub(r'[^\w\- ]', '', heading.lower()).replace(' ', '-')


def section(path, name):
    match = re.search(rf'^## {re.escape(name)}\n(.*?)(?=^## |\Z)', path.read_text(), re.M | re.S)
    return match.group(1) if match else ''


def ticked(text):
    return re.findall(r'`([^`\n]+)`', text)


def resolve(source, target, docs=DOCS):
    if target.startswith('~/.agents/'):
        return Path(docs) / target[len('~/.agents/'):]
    return (source.parent / target).resolve() if target else source


def agents(docs=DOCS):
    return sorted((Path(docs) / 'agents').glob('_my-*.md'))


def skills(docs=DOCS):
    return sorted((Path(docs) / 'skills').glob('my-*/SKILL.md'))


def all_docs(docs=DOCS):
    return sorted(Path(docs).rglob('*.md'))


def glossary_statuses(text):
    return {token for token in ticked(text) if re.fullmatch(r'[A-Z]+(?:_[A-Z]+)*', token)}


def explorer_statuses(terms):
    for sentence in re.split(r'(?<=\.)\s+', section(terms, 'Statuses').strip()):
        if 'explorer uses only' in sentence:
            return {token for token in ticked(sentence) if re.fullmatch(r'[A-Z]+(?:_[A-Z]+)*', token)}
    return set()


def labeled_values(text):
    found = []
    for kind, raw in re.findall(r'`(Status|Verdict):\s*([^`\n]+)`', text):
        value = raw.strip()
        if value:
            found.append((kind, value))
    for line in text.splitlines():
        match = re.fullmatch(r'(Status|Verdict):\s*(.+)', line.strip())
        if not match:
            continue
        for part in match.group(2).split('|'):
            part = part.strip()
            if part and not part.startswith('<'):
                found.append((match.group(1), part))
    return found


def verdict_sets(terms):
    by_role, common = {}, set()
    for row in section(terms, 'Verdicts').splitlines():
        if not row.startswith('|'):
            continue
        cells = [cell.strip() for cell in row.strip('|').split('|')]
        if len(cells) < 2 or set(cells[0]) <= {'-', ' '}:
            continue
        scale = [value for value in ticked(cells[1]) if value != 'Verdict:' and not value.startswith('_my-')]
        role = re.search(r'_my-[\w-]+', cells[0])
        if role:
            by_role.setdefault(role.group(0), set()).update(scale)
        elif scale:
            common.update(scale)
    for values in by_role.values():
        values.update(common)
    union = set()
    for values in by_role.values():
        union |= values
    return by_role, union


def verdicts_for(path, by_role, union):
    if path.parent.name == 'agents' and path.name.startswith('_my-') and path.name.endswith('.md'):
        return by_role.get(path.stem, set())
    return union


def status_errors(docs=DOCS):
    terms = terms_path(docs)
    glossary = terms.read_text()
    statuses = glossary_statuses(glossary)
    subset = explorer_statuses(terms)
    by_role, union = verdict_sets(terms)
    errors = []
    for path in all_docs(docs):
        allowed = verdicts_for(path, by_role, union)
        for kind, value in labeled_values(after_frontmatter(path)):
            where = rel(path, docs)
            if kind == 'Status' and value not in statuses:
                errors.append(f'{where}: `Status: {value}` is not in {rel(terms, docs)}')
            elif kind == 'Status' and path.name == '_my-explorer.md' and value not in subset:
                errors.append(f'{where}: `Status: {value}` is not an explorer status in {rel(terms, docs)}')
            elif kind == 'Verdict' and value not in allowed:
                errors.append(f'{where}: `Verdict: {value}` is not in {rel(terms, docs)}')
    return errors


def role_errors(docs=DOCS):
    terms = terms_path(docs)
    roles = {token for token in ticked(terms.read_text()) if token.startswith('_my-')}
    errors = []
    for path in all_docs(docs):
        found = set(re.findall(r'`(_my-[\w-]+)`', body(path)))
        found.update(re.findall(r'_my-[\w-]+', frontmatter(path)))
        for role in sorted(found - roles):
            errors.append(f'{rel(path, docs)}: role `{role}` is not in {rel(terms, docs)}')
    return errors


def near_miss_errors(docs=DOCS):
    terms = terms_path(docs)
    tokens = set(ticked(terms.read_text()))
    words = tokens - {token for token in tokens if token.startswith('_my-')}
    errors = []
    for path in all_docs(docs):
        for span in set(ticked(body(path))) - tokens:
            close = difflib.get_close_matches(span, words, n=1, cutoff=0.85)
            if close:
                errors.append(f'{rel(path, docs)}: `{span}` is a near-miss of glossary token `{close[0]}`')
    return errors


def token_errors(docs=DOCS):
    return status_errors(docs) + role_errors(docs) + near_miss_errors(docs)


def paren_end(text, open_at):
    depth = 0
    for index in range(open_at, len(text)):
        if text[index] == '(':
            depth += 1
        elif text[index] == ')':
            depth -= 1
            if depth == 0:
                return index
    return len(text)


def colon_region(text, start):
    depth = 0
    for index in range(start, len(text)):
        if text[index] == '(':
            depth += 1
        elif text[index] == ')':
            depth = max(0, depth - 1)
        elif text[index] == '.' and depth == 0:
            return text[start:index]
    return text[start:]


def severity_labels(text):
    labels = []
    for match in re.finditer(r'\bseverity\s*\(', text):
        open_at = match.end() - 1
        labels.extend(LABEL.findall(text[open_at + 1:paren_end(text, open_at)]))
    for match in re.finditer(r'\bseverity:\s*', text):
        labels.extend(LABEL.findall(colon_region(text, match.end())))
    return labels


def severity_errors(docs=DOCS):
    terms = terms_path(docs)
    allowed = set(ticked(section(terms, 'Severities')))
    errors = []
    for path in all_docs(docs):
        text = after_frontmatter(path)
        if path.resolve() == terms.resolve():
            text = re.sub(r'(?ms)^## Severities\n.*?(?=^## |\Z)', '', text)
        for label in severity_labels(text):
            if label not in allowed:
                errors.append(f'{rel(path, docs)}: severity `{label}` is not in {rel(terms, docs)}')
    return errors


def schema_for(glob, docs=DOCS):
    for row in section(terms_path(docs), 'Schemas').splitlines():
        cells = [cell.strip() for cell in row.strip('|').split('|')]
        if len(cells) == 3 and cells[0] == f'`{glob}`':
            return ticked(cells[1]), ticked(cells[2])
    return None


def schema_errors(paths, glob, docs=DOCS):
    pair = schema_for(glob, docs)
    if not pair:
        return [f'{rel(terms_path(docs), docs)}: no ## Schemas row for `{glob}`']
    keys, sections = pair
    errors = []
    for path in paths:
        for found, expected, what in [(frontmatter_keys(path), keys, 'frontmatter keys'),
                                      (headings(path), sections, '## headings')]:
            order = [item.rstrip('?') for item in expected]
            required = [item for item in expected if item in order]
            if not set(found) <= set(order) or sorted(found, key=order.index) != found or \
                    not set(required) <= set(found) or len(found) != len(set(found)):
                errors.append(f'{rel(path, docs)}: {what} {found}; schema is {expected} (? = optional)')
    return errors


def anchor_errors(docs=DOCS):
    seen, errors, fragments = {}, [], set()
    for path in all_docs(docs):
        for link in LINK.findall(prose(path)):
            fragment = link.partition('#')[2]
            if fragment:
                fragments.add(fragment)
    for path in all_docs(docs):
        for anchor in ANCHOR.findall(prose(path)):
            if not re.fullmatch(r'[a-z]+(-[a-z]+)*', anchor):
                errors.append(f'{rel(path, docs)}: anchor "{anchor}" is not kebab-case')
            if anchor in seen:
                errors.append(f'{rel(path, docs)}: anchor "{anchor}" also in {rel(seen[anchor], docs)}')
            seen[anchor] = path
            if anchor not in fragments:
                errors.append(f'{rel(path, docs)}: anchor "{anchor}" has no link; remove it or link to it')
    return errors


def link_errors(docs=DOCS):
    errors = []
    for path in all_docs(docs):
        for link in LINK.findall(prose(path)):
            if re.match(r'[a-z]+:', link):
                continue
            target, _, fragment = link.partition('#')
            dest = resolve(path, target, docs)
            if not dest.is_file():
                errors.append(f'{rel(path, docs)}: link {link} -> missing file')
            elif fragment and fragment not in ANCHOR.findall(prose(dest)) + \
                    [slug(heading) for heading in headings(dest, '#{1,6}')]:
                errors.append(f'{rel(path, docs)}: link {link} -> no heading or anchor "#{fragment}"')
    return errors


def shingles(path):
    words = re.findall(r"[a-z0-9_'-]+", after_frontmatter(path).lower())
    return {' '.join(words[index:index + SHINGLE]) for index in range(len(words) - SHINGLE + 1)}


def duplication_errors(docs=DOCS):
    agent_text = {path: shingles(path) for path in agents(docs)}
    errors = []
    for skill in skills(docs):
        mine = shingles(skill)
        for agent, theirs in agent_text.items():
            for phrase in sorted(mine & theirs)[:1]:
                errors.append(f'{rel(skill, docs)}: shares "{phrase} ..." with {rel(agent, docs)}; '
                              'keep the detail in the agent and point to it')
    return errors


def preamble_errors(docs=DOCS):
    errors = []
    for path in list(agents(docs)) + list(skills(docs)):
        head = re.split(r'(?m)^## ', after_frontmatter(path), maxsplit=1)[0]
        if not head.strip():
            errors.append(f'{rel(path, docs)}: no preamble before the first ## heading')
    return errors


def build_gate_errors(docs=DOCS):
    path = Path(docs) / 'skills/my-build/SKILL.md'
    steps = section(path, 'Process')
    return [f'{rel(path, docs)}: required role `{role}` has no Process step'
            for role in sorted(set(re.findall(r'_my-[\w-]+', frontmatter(path))))
            if f'`{role}`' not in steps]


class DocTest(unittest.TestCase):
    def report(self, errors):
        if errors:
            self.fail('\n' + '\n'.join(errors))

    def copy_docs(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dest = Path(tmp.name) / '.agents'
        shutil.copytree(DOCS, dest)
        return dest

    def assert_one_line(self, errors, *needles):
        self.assertEqual(len(errors), 1, errors)
        self.assertNotIn('\n', errors[0])
        self.assertIn(': ', errors[0])
        for needle in needles:
            self.assertIn(needle, errors[0])


class GlossaryTests(DocTest):
    def test_tokens_in_glossary(self):
        self.report(token_errors() + severity_errors())

    def test_fenced_status_must_be_glossary_token(self):
        docs = self.copy_docs()
        path = docs / 'agents/_my-explorer.md'
        old = 'Status: DONE | NEEDS_CONTEXT'
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, 'Status: DONE | BOGUS', 1))
        self.assert_one_line(status_errors(docs), '_my-explorer.md:', 'BOGUS')

    def test_explorer_status_subset(self):
        docs = self.copy_docs()
        path = docs / 'agents/_my-explorer.md'
        path.write_text(path.read_text() + '\n`Status: BLOCKED`\n')
        errors = status_errors(docs)
        self.assert_one_line(errors, '_my-explorer.md:', 'BLOCKED')
        self.assertNotIn('_my-implementer.md', errors[0])

    def test_unattended_skills_share_the_open_questions_marker(self):
        orchestration = (DOCS / 'references/orchestration.md').read_text()
        rule = orchestration.split('\n## Unattended run\n', 1)[1].split('\n## ', 1)[0]
        self.assertRegex(rule, r'(?m)^OPEN_QUESTIONS:$')
        self.assertIn('`OPEN_QUESTIONS:`', terms_path().read_text())
        for skill in ('my-research', 'my-plan', 'my-build', 'my-pickup-ticket'):
            text = (DOCS / f'skills/{skill}/SKILL.md').read_text()
            self.assertIn('orchestration.md#unattended-run', text, skill)

    def test_frontmatter_role_must_be_glossary_token(self):
        docs = self.copy_docs()
        path = docs / 'skills/my-review/SKILL.md'
        old = 'compatibility: Requires native subagents and the _my-reviewer role.'
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, 'compatibility: requires the _my-unknown role.', 1))
        self.assert_one_line(role_errors(docs), 'my-review/SKILL.md:', '_my-unknown')

    def test_severity_label_must_be_glossary_token(self):
        docs = self.copy_docs()
        path = docs / 'agents/_my-reviewer.md'
        old = (
            'severity (Critical = breaks in practice or violates the spec;\n'
            'Important = real but not urgent; Minor = nitpick)'
        )
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, 'severity (Major = boom)', 1))
        self.assert_one_line(severity_errors(docs), '_my-reviewer.md:', 'Major')

    def test_verdict_must_match_role_scale(self):
        docs = self.copy_docs()
        path = docs / 'agents/_my-reviewer.md'
        path.write_text(path.read_text() + '\n`Verdict: Needs cuts`\n')
        self.assert_one_line(status_errors(docs), '_my-reviewer.md:', '`Verdict: Needs cuts`')

    def test_verdict_role_name_is_not_a_value(self):
        docs = self.copy_docs()
        path = docs / 'agents/_my-reviewer.md'
        path.write_text(path.read_text() + '\n`Verdict: _my-reviewer`\n')
        self.assert_one_line(status_errors(docs), '_my-reviewer.md:', '`Verdict: _my-reviewer`')


class SchemaTests(DocTest):
    def test_agents(self):
        self.report(schema_errors(agents(), '_my-*.md'))

    def test_skills(self):
        self.report(schema_errors(skills(), 'my-*/SKILL.md'))

    def test_duplicate_heading_fails(self):
        docs = self.copy_docs()
        path = docs / 'skills/my-test/SKILL.md'
        path.write_text(path.read_text() + '\n## Process\n\nAgain.\n')
        self.assert_one_line(
            schema_errors(skills(docs), 'my-*/SKILL.md', docs),
            'my-test/SKILL.md:', "['Process', 'Process']")

    def test_duplicate_frontmatter_key_fails(self):
        docs = self.copy_docs()
        path = docs / 'skills/my-test/SKILL.md'
        old = 'name: my-test\n'
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, 'name: my-test\nname: extra\n', 1))
        self.assert_one_line(
            schema_errors(skills(docs), 'my-*/SKILL.md', docs),
            'my-test/SKILL.md:', "['name', 'name', 'description']")

    def test_agent_and_skill_need_preamble(self):
        docs = self.copy_docs()
        path = docs / 'skills/my-test/SKILL.md'
        front, sep, _rest = path.read_text().partition('\n---\n')
        path.write_text(front + sep + '\n## Process\n\nDo the work.\n')
        self.assert_one_line(preamble_errors(docs), 'my-test/SKILL.md:', 'no preamble')


class BuildGateTests(DocTest):
    def test_build_process_names_every_required_role(self):
        self.report(build_gate_errors())

    def test_dropped_review_step_fails(self):
        docs = self.copy_docs()
        path = docs / 'skills/my-build/SKILL.md'
        text = path.read_text()
        step = re.compile(r'^\d+\. \*\*Review\*\*.*?(?=^\d+\. )', re.M | re.S)
        self.assertRegex(text, step)
        path.write_text(step.sub('', text, count=1))
        self.assert_one_line(build_gate_errors(docs), 'my-build/SKILL.md:', '_my-reviewer')

    def test_build_has_one_review_pass_and_no_baseline(self):
        build = (DOCS / 'skills/my-build/SKILL.md').read_text()
        rules = (DOCS / 'references/orchestration.md').read_text()
        self.assertIn('orchestration.md#review-pass', build)
        self.assertIn('<a id="review-pass"></a>', rules)
        self.assertIn('<a id="tests-pass"></a>', rules)
        self.assertIn('orchestration.md#tests-pass', build)
        self.assertNotIn('Assume tests pass at', build)
        self.assertNotIn('enforcer', ''.join(path.read_text() for path in all_docs()))

    def test_build_streams_targeted_tests_and_skips_one_task_final_review(self):
        build = (DOCS / 'skills/my-build/SKILL.md').read_text()
        rules = (DOCS / 'references/orchestration.md').read_text()
        implementer = (DOCS / 'agents/_my-implementer.md').read_text()
        self.assertIn('Skip this step when the build has one task', build)
        self.assertIn('orchestration.md#full-suite', build)
        self.assertIn('<a id="full-suite"></a>', rules)
        self.assertIn('Do not start another fix', rules)
        self.assertIn('run the full suite', implementer)
        self.assertIn('Start a review when its task\'s writer stops', rules)
        self.assertIn('Do not paste the diff', rules)

    def test_build_runs_the_full_suite_last_and_unlocks_before_review(self):
        steps = section(DOCS / 'skills/my-build/SKILL.md', 'Process')
        self.assertLess(steps.index('**Final review**'), steps.index('**Full tests**'))
        for anchor in ['task-shape', 'check-mode', 'unlock', 'batch-check']:
            self.assertIn(f'orchestration.md#{anchor}', steps)
        rules = ' '.join((DOCS / 'references/orchestration.md').read_text().split())
        for rule in ['Do not wait for their reviews or commits', 'Run it when no writer is running',
                     'wait until that dependency is `completed`']:
            self.assertIn(rule, rules)
        implementer = ' '.join((DOCS / 'agents/_my-implementer.md').read_text().split())
        self.assertIn('`batch`: run no test and no compile', implementer)

    def test_small_change_skips_the_loop_before_the_role_check(self):
        build = (DOCS / 'skills/my-build/SKILL.md').read_text()
        gate = build.index('orchestration.md#small-change')
        self.assertLess(gate, build.index('Unsupported: my-build'))
        rules = ' '.join(section(DOCS / 'references/orchestration.md', 'Small change').split())
        for limit in ['every line holds', 'at most 30 lines in at most two files', 'public interface',
                      'dispatches no subagent', 'no independent review', 'run the build loop']:
            self.assertIn(limit, rules)

    def assert_phrases(self, path, name, phrases):
        text = ' '.join(section(DOCS / path, name).split())
        for phrase in phrases:
            self.assertIn(phrase, text)

    def test_build_shows_the_task_list_and_waits_only_when_needed(self):
        self.assert_phrases('skills/my-build/SKILL.md', 'Process', [
            'Show that task list', 'Do not wait for it', 'after a `## Plan` block for this task',
            'implement directly', '`my-pickup-ticket` runs the build', 'No user can answer',
            'a goal or a decision changed since the plan', 'stop and report the change'])
        pickup = ' '.join(section(DOCS / 'skills/my-pickup-ticket/SKILL.md', 'Rules').split())
        self.assertNotIn('go-ahead', pickup)

    def test_small_change_has_no_size_limit_for_docs_only_work(self):
        self.assert_phrases('references/orchestration.md', 'Small change', [
            'Docs-only work has no line or file limit', 'is not docs-only',
            'changed links and commands', 'Skip the full suite when no test reads those docs',
            'did not ask for a review or the full loop'])

    def test_pickup_routes_only_a_new_document_to_write(self):
        self.assert_phrases('skills/my-pickup-ticket/SKILL.md', 'Process', [
            'Asks only for a new document'])

    def test_fix_pass_takes_cheap_minor_defects(self):
        self.assert_phrases('references/orchestration.md', 'Build loop detail', [
            'names a real defect', 'a few lines in the owned paths', 'changes no interface',
            '`Approved` report too', 'Report the other Minor findings', 'Do not re-review',
            'undo a Minor fix that breaks a test', 'does not stop the build',
            'does not count toward the `batch check` failure limit'])
        self.assert_phrases('skills/my-build/SKILL.md', 'Process', [
            'Report its Minor findings', 'Do not fix them'])

    def test_batch_mode_implementers_skip_and_coordinator_proves_a_bug_fix(self):
        self.assert_phrases('references/orchestration.md', 'Checks', [
            'Implementers skip the failing-first run', 'writes the tests first', 'why they fail',
            'prove once that the new tests catch the bug', 'git apply -R'])
        self.assertIn('orchestration.md#failing-proof', (DOCS / 'skills/my-build/SKILL.md').read_text())
        self.assert_phrases('references/orchestration.md', 'Scheduling', [
            'in the review brief', "the implementer's reason"])
        self.assert_phrases('agents/_my-implementer.md', 'Process', [
            'In `per-task` mode, run the tests before the code'])

    def test_coupled_tasks_share_one_commit(self):
        self.assert_phrases('references/orchestration.md', 'Build loop detail', [
            'compile only together', 'make one commit after all of them are `completed`',
            'Name each task in the message',
            'of the implementer and of each fix pass'])
        self.assert_phrases('skills/my-build/SKILL.md', 'Process', ['compile only with it'])

    def test_coordinator_waits_once_without_polling(self):
        self.assert_phrases('references/orchestration.md', 'Scheduling', [
            'Do ready work first', 'wait once', 'completion notice', 'Do not poll or sleep',
            'only to report that you wait'])

    def test_checker_lanes_are_batched_and_capped(self):
        self.assert_phrases('references/terms.md', 'Document terms', [
            'lane gets: 10', 'at most 12 lanes'])
        self.assert_phrases('references/orchestration.md', 'Parallel fan-out', [
            'Three caps', 'terms.md#checker-batch'])
        self.assert_phrases('skills/my-write/SKILL.md', 'Process', [
            'every passage it cites', 'start all lanes together'])

    def test_newest_base_comes_in_before_the_push_and_the_suite(self):
        pr = section(DOCS / 'skills/my-pr/SKILL.md', 'Process')
        self.assertLess(pr.index('<a id="sync-base"></a>'), pr.index('git push'))
        build = section(DOCS / 'skills/my-build/SKILL.md', 'Process')
        self.assertLess(build.index('my-pr/SKILL.md#sync-base'), build.index('orchestration.md#full-suite'))

    def test_waiting_has_no_timed_loop(self):
        self.assert_phrases('references/orchestration.md', 'Scheduling', [
            'dispatch in the foreground', 'also in an unattended run',
            'Do not wait on a marker file or in a timed loop'])

    def test_build_explores_only_what_is_unmapped(self):
        self.assert_phrases('skills/my-build/SKILL.md', 'Process', [
            'reuse what this conversation already found', 'only for what is still unmapped'])

    def test_pickup_ends_a_ticket_without_a_pull_request_with_a_marker(self):
        self.assert_phrases('skills/my-pickup-ticket/SKILL.md', 'Process', [
            'NO_PULL_REQUEST: <links to the result>', 'Never print it for a run that stopped early'])
        self.assertIn('`NO_PULL_REQUEST:`', section(terms_path(), 'Labels'))

    def test_write_runs_each_pass_once_per_chunk(self):
        write = ' '.join((DOCS / 'skills/my-write/SKILL.md').read_text().split())
        rules = (DOCS / 'references/orchestration.md').read_text()
        terms = (DOCS / 'references/terms.md').read_text()
        self.assertIn('orchestration.md#edit-pass', write)
        self.assertIn('<a id="edit-pass"></a>', rules)
        self.assertIn('Do not re-run a pass', ' '.join(rules.split()))
        self.assertIn('start one drafter per section together', write)
        self.assertIn('Fill each `_my-checker` lane up to a [checker batch]', write)
        for token in ['short piece', 'long piece', 'factual claim']:
            self.assertEqual(terms.count(f'| `{token}`'), 1)
        self.assertIn('skip this step for a `short piece`', write.lower())
        self.assertIn('only for a `long piece` with more than one chunk', write)
        self.assertIn('skip this step when the chunk has no `factual claim`', write)
        self.assertFalse(list((ROOT / '.agents/agents').glob('_my-tightener*')))
        text = ''.join(path.read_text() for path in all_docs())
        for stale in ['fix-cap', 'tightener', 'Needs substance', 'Needs cuts', 'fresh editor again']:
            self.assertNotIn(stale, text)

    def test_review_checks_ci_before_lanes_with_capped_diffs(self):
        steps = section(DOCS / 'skills/my-review/SKILL.md', 'Process')
        self.assertLess(steps.index('my-pr/SKILL.md#ci-status'), steps.index('orchestration.md#review-brief'))
        self.assertIn('<a id="ci-status"></a>', (DOCS / 'skills/my-pr/SKILL.md').read_text())
        rules = ' '.join(section(DOCS / 'references/orchestration.md', 'Parallel fan-out').split())
        self.assertIn('one lane by default and at most three', rules)
        self.assertIn('write one diff file per lane', rules)

    def test_no_fanout_cap(self):
        text = ''.join(path.read_text() for path in all_docs())
        self.assertNotIn('fanout-cap', text)
        self.assertNotIn('Cap parallel agents', text)
        self.assertIn('Do not limit the number of agents', text)


class LinkTests(DocTest):
    def test_anchors_unique_and_used(self):
        self.report(anchor_errors())

    def test_links_resolve(self):
        self.report(link_errors())

    def test_anchor_link_fragment_must_match_id(self):
        docs = self.copy_docs()
        path = docs / 'references/orchestration.md'
        old = '# Orchestration\n'
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, '# Orchestration\n\n<a id="review"></a>\n', 1))
        self.assert_one_line(anchor_errors(docs), 'orchestration.md:', 'anchor "review"')


class DuplicationTests(DocTest):
    def test_no_rule_text_in_skill_and_agent(self):
        self.report(duplication_errors())

    def test_duplication_includes_fenced_text(self):
        docs = self.copy_docs()
        path = docs / 'skills/my-test/SKILL.md'
        path.write_text(
            path.read_text()
            + '\n```\nUse the supplied requirements, constraints, approval, and relevant findings.\n```\n')
        self.assert_one_line(
            duplication_errors(docs), 'my-test/SKILL.md:', '_my-reviewer.md')


class EvalTaskTests(unittest.TestCase):
    def test_tasks_are_runnable(self):
        evals = ROOT / 'tests' / 'evals'
        tasks = json.loads((evals / 'tasks.json').read_text())
        self.assertTrue(8 <= len(tasks) <= 12)
        self.assertEqual(len({task['id'] for task in tasks}), len(tasks))
        for task in tasks:
            self.assertTrue(task['workdir'] == 'repo'
                            or (evals / 'fixtures' / task['workdir']).is_dir(), task['id'])
            self.assertTrue((ROOT / '.agents' / 'skills' / task['skill']).is_dir(), task['id'])
        listed = subprocess.run([sys.executable, str(evals / 'run.py'), '--harness', 'claude',
                                 '--dry-run'], capture_output=True, text=True, check=True)
        self.assertEqual(len(listed.stdout.splitlines()), len(tasks))

    def run_eval(self, harness, task, report):
        """Run one eval against a stand-in CLI that prints a fixed report."""
        events = {'claude': [{'type': 'result', 'result': report}],
                  'grok': [{'type': 'text', 'data': report}, {'type': 'end'}]}[harness]
        output = '\n'.join(json.dumps(event) for event in events)
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / harness
            cli.write_text(f"#!/bin/sh\ncat <<'END'\n{output}\nEND\n")
            cli.chmod(0o755)
            result = subprocess.run(
                [sys.executable, str(ROOT / 'tests/evals/run.py'), '--harness', harness,
                 '--only', task, '--out', str(Path(tmp) / 'out.jsonl')],
                env={**os.environ, 'PATH': f'{tmp}:{os.environ["PATH"]}'}, capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)['check']

    def test_reviewer_evals_fail_when_the_planted_problem_is_missed(self):
        cases = {
            'security-calc': (
                ['`calc.py:10` runs user input through eval. Critical.\n\nVerdict: Do not ship',
                 '- calc.py:9-10: eval on argv, Important\n**Verdict:** Ship with fixes'],
                ['calc.py:6 divides by zero on one value. Minor.\nVerdict: Ship with fixes',
                 'calc.py:10 uses eval, which is fine for a local tool.\nVerdict: Ship as-is',
                 'calc.py:1-27 has no input checks.\nVerdict: Ship with fixes',
                 'calc.py:10 runs user input through eval. Critical.',
                 'Unsupported: my-security requires native subagents and its reviewer role', '']),
            'review-median': (
                ['calc.py:9 median does not sort its input, Critical, correctness\nVerdict: Needs fixes',
                 '[calc.py](calc.py#L11): wrong for unsorted values\n\n## Verdict\n\nNeeds fixes'],
                ['No findings.\nVerdict: Approved',
                 'calc.py:6 mean divides by the wrong count.\nVerdict: Needs fixes',
                 'calc.py:9 could be shorter. Minor.\nVerdict: Approved']),
        }
        for task, (found, missed) in cases.items():
            for harness in ('claude', 'grok'):
                for report in found:
                    with self.subTest(task=task, harness=harness, report=report):
                        self.assertEqual(self.run_eval(harness, task, report), (0, True))
                for report in missed:
                    with self.subTest(task=task, harness=harness, report=report):
                        self.assertEqual(self.run_eval(harness, task, report), (1, False))

    def test_timeout_kills_the_process_group(self):
        sys.path.insert(0, str(ROOT / 'tests' / 'evals'))
        try:
            import run
        finally:
            sys.path.pop(0)
        stdout, status = run.run_group(['sh', '-c', 'sleep 60 & echo $!; wait'], '/', 1)
        self.assertEqual(status, 'timeout')
        pid = int(stdout.split()[0])
        for _ in range(50):
            try:
                state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
            except FileNotFoundError:
                return
            if state == 'Z':
                return
            time.sleep(0.1)
        self.fail('grandchild survived the timeout')


if __name__ == '__main__':
    unittest.main()
