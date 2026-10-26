"""Skills Arc can consult during a developer job: short, practical guides in developer-skills/.

Each skill is one Markdown file whose first line is `description: <one line>`. The host lists
index() in the opening message and returns read(name) when the model asks for one skill.
Names come from the model, so read() accepts only the exact name of a file in the folder, or of a
learned skill the bench promoted (developer_skill_learning, M1.24).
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


def hand_written():
    return _names()


def _learned():
    """{name: path} of skills learned from verified jobs and promoted by the bench (M1.24); a hand-written
    skill of the same name always wins. A broken learned folder never breaks the index."""
    try:
        import developer_skill_learning
        found = developer_skill_learning.promoted()
    except (ImportError, OSError, ValueError):
        return {}
    own = set(_names())
    return {name: path for name, path in found.items() if name not in own and _NAME.fullmatch(name)}


def _paths():
    return {**{name: SKILLS_DIR / (name + '.md') for name in _names()}, **_learned()}


def index():
    """[(name, one-line description)] for every skill, sorted by name."""
    rows = []
    for name, path in sorted(_paths().items()):
        try:
            rows.append((name, _description(path.read_text(encoding='utf-8'))))
        except (OSError, ValueError):
            if path.parent == SKILLS_DIR:
                raise
    return rows


def read(name):
    """The full text of one skill. ValueError for an unknown name or anything path-like."""
    paths = _paths()
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name not in paths:
        raise ValueError(f'unknown skill: {str(name)[:80]!r}; available: {", ".join(sorted(paths))}')
    return paths[name].read_text(encoding='utf-8')
