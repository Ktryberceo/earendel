"""Skills Arc can consult during a developer job: short, practical guides in developer-skills/.

Each skill is one Markdown file whose first line is `description: <one line>`. The host lists
index() in the opening message and returns read(name) when the model asks for one skill.
Names come from the model, so read() accepts only the exact name of a file in the folder.
"""
from pathlib import Path
import re

SKILLS_DIR = Path(__file__).resolve().parent / 'developer-skills'
_NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
_PREFIX = 'description:'


def _names():
    return sorted(path.stem for path in SKILLS_DIR.glob('*.md')
                  if path.is_file() and not path.is_symlink() and _NAME.fullmatch(path.stem))


def _description(text):
    first = text.split('\n', 1)[0]
    if not first.startswith(_PREFIX) or not first[len(_PREFIX):].strip():
        raise ValueError('skill file must start with "description: ..."')
    return first[len(_PREFIX):].strip()


def index():
    """[(name, one-line description)] for every skill, sorted by name."""
    return [(name, _description((SKILLS_DIR / (name + '.md')).read_text(encoding='utf-8')))
            for name in _names()]


def read(name):
    """The full text of one skill. ValueError for an unknown name or anything path-like."""
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name not in _names():
        raise ValueError(f'unknown skill: {str(name)[:80]!r}; available: {", ".join(_names())}')
    return (SKILLS_DIR / (name + '.md')).read_text(encoding='utf-8')
