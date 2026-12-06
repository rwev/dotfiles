"""Lint the Markdown this checkout still owns under .agents/."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / '.agents'
LINK = re.compile(r'\]\(([^)\s]+)\)')
GONE = (
    DOCS / 'skills',
    DOCS / 'agents',
    DOCS / 'references',
    ROOT / '.claude/templates/agents',
    ROOT / '.opencode/templates/agents',
    ROOT / '.grok/templates/agents',
    ROOT / '.pi/templates/agents',
    ROOT / '.copilot/agents',
)


def owned_markdown():
    return sorted(path for path in DOCS.rglob('*.md') if 'vendor' not in path.parts)


def resolve_link(source, target):
    if target.startswith(('http://', 'https://', 'mailto:')):
        return None
    if target.startswith('~/.agents/pstack'):
        return None
    if target.startswith('~/.agents/'):
        return DOCS / target[len('~/.agents/'):].split('#', 1)[0]
    path = target.split('#', 1)[0]
    if not path:
        return None
    return (source.parent / path).resolve()


class DocTests(unittest.TestCase):
    def test_local_roster_is_gone(self):
        for path in GONE:
            self.assertFalse(path.exists(), path)

    def test_owned_docs_remain(self):
        self.assertTrue((DOCS / 'AGENTS.md').is_file())
        self.assertTrue((DOCS / 'personas/my-humble-servant.md').is_file())
        self.assertEqual([path.relative_to(DOCS).as_posix() for path in owned_markdown()],
                         ['AGENTS.md', 'personas/my-humble-servant.md'])

    def test_defaults_point_at_pstack(self):
        text = (DOCS / 'AGENTS.md').read_text()
        self.assertIn('~/.agents/pstack', text)
        self.assertNotIn('_my-', text)
        self.assertNotIn('my-build', text)
        self.assertNotIn('outward-facing', text)
        self.assertNotIn('unless explicitly asked', text)

    def test_links_resolve(self):
        for path in owned_markdown():
            for target in LINK.findall(path.read_text()):
                resolved = resolve_link(path, target)
                if resolved is None:
                    continue
                self.assertTrue(resolved.is_file(), f'{path}: {target}')
