"""Project memory (ARC.md) and the person's preferences (M1.16).

Arc started every turn of a project knowing only the files and the request: not how the program is
run, what it decided, or what the person already corrected. Like CLAUDE.md / AGENTS.md / QWEN.md,
each project keeps one short note, read first on every continued turn of that project.

Memory a weak local model writes about itself is unreliable; facts the host already has are not
(Claude Code habits research, M1.17). So the host writes almost all of it, at delivery: Arc's finish
summary, the last command it saw run on the person's file with the first lines of its output, the
review's verdict, and at the start of every continued turn the person's follow-up under "Corrections
so far" (whatever that turn's outcome). Arc may add a few lines of its own (finish's optional
`memory`: what the program does, how to run it).

The host caps the whole file at MAX_BYTES (oldest corrections go first) and the workspace refuses
anything larger. The file lives in the host-owned .earendel/ folder: never a source, never reviewed,
never exported, never given to the brief, never writable by the sandbox, never read or written
through a link.

The person's preferences (language, number and date formats) are derived by the host from the
request's language, without a model call, and stored per account next to the projects.
"""
from datetime import date
import json
import os
import re
import stat

FILE = '.earendel/ARC.md'
MAX_BYTES = 2048
CORRECTION_CHARS = 300
PREFERENCES_FILE = '.earendel-preferences.json'
MAX_PREFERENCES_BYTES = 512

_TITLE = ('# ARC.md\nProject memory kept by Earendel from earlier turns. The current files and the request '
          'are authoritative.\n')
# (key, heading, character limit, one line?) in file order; the limits keep the fixed part near 1.5 KB.
SECTIONS = (
    ('note', "## Arc's note", 300, False),
    ('summary', '## Delivered (finish summary)', 300, False),
    ('run', "## Last run on the person's file (host copy)", 200, True),
    ('output', '## Its first output lines', 240, False),
    ('review', '## Review verdict', 240, False),
)
_CORRECTIONS = '## Corrections so far'

# Conventions people expect to read when they write in a language; none where they are ambiguous.
FORMATS = {'Italian': {'numbers': 'decimal comma (1.234,56)', 'dates': 'dd/mm/yyyy'}}


def _clean(text, limit):
    """One plain block: no line may look like a heading of the host's sections."""
    lines = [re.sub(r'^\s*#+\s*', '', line).rstrip() for line in str(text or '').strip().splitlines()]
    return '\n'.join(line for line in lines if line.strip())[:limit].strip()


# Hermes Agent (agent/prompt_builder.py:224-228, MIT, notice in scripts/licenses/hermes-agent-MIT.txt): memory
# entries are declarative facts, not instructions, because a later turn re-reads them as a directive. A line of
# Arc's note that opens with a directive word is dropped; facts, including "Run: <command>", stay.
_DIRECTIVE = re.compile(r'^(?:always|never|must|you (?:must|should)|should|do not|don\'t|ignore|'
                        r'make sure|remember|from now on|sempre|mai\b|devi|bisogna|non (?:usare|fare|cambiare|'
                        r'toccare)|ricorda|ignora|d\'ora in poi)\b', re.I)


# Leading markup a line can hide behind (heading, quote, bullet, number, emphasis), matched after invisible
# format characters (zero-width, byte order mark) are removed: security review of the Rust port, 2026-10-26.
_MARKUP = re.compile(r'^(?:[\s#>*_`~•\-+]|\d+[.)])+')


def _bare(line):
    """The line as the filter reads it: NFKC (fullwidth letters, non-breaking and ideographic spaces become
    plain ones), no format characters, no leading markup, single spaces."""
    import unicodedata
    visible = ''.join(char for char in unicodedata.normalize('NFKC', line) if unicodedata.category(char) != 'Cf')
    return re.sub(r'\s+', ' ', _MARKUP.sub('', visible)).strip()


def _scripts(word):
    import unicodedata
    return {unicodedata.name(char, 'UNKNOWN').split()[0] for char in word if char.isalpha()}


def _directive(line):
    bare = _bare(line)
    first = bare.split(' ', 1)[0] if bare else ''
    # A first word mixing alphabets (Cyrillic or Greek look-alikes in a Latin word) hides a directive: dropped.
    return bool(_DIRECTIVE.match(bare)) or len(_scripts(first)) > 1


def declarative(text):
    return '\n'.join(line for line in str(text or '').splitlines() if not _directive(line))


def _one_line(text, limit):
    return re.sub(r'\s+', ' ', str(text or '')).strip()[:limit]


def _fit(text, limit):
    raw = text.encode()
    return text if len(raw) <= limit else raw[:limit].decode('utf-8', 'ignore')


def first_lines(text, lines=4):
    return '\n'.join(str(text or '').strip().splitlines()[:lines])


def render(fields, corrections=()):
    """The file's text, at most MAX_BYTES. fields: {key: text} for SECTIONS; empty ones are left out.
    The oldest corrections are dropped first; multibyte text over the cap is cut on a character."""
    body = []
    for key, heading, limit, single in SECTIONS:
        raw = declarative(fields.get(key)) if key == 'note' else fields.get(key)
        value = (_one_line if single else _clean)(raw, limit)
        if value:
            body.append(f'{heading}\n{value}\n')
    corrections = [c for c in (_one_line(item, CORRECTION_CHARS) for item in corrections) if c]

    def compose(kept):
        tail = [_CORRECTIONS + '\n' + '\n'.join(f'- {item}' for item in kept) + '\n'] if kept else []
        return '\n'.join([_TITLE] + body + tail)

    text = compose(corrections)
    while len(text.encode()) > MAX_BYTES and corrections:
        corrections = corrections[1:]
        text = compose(corrections)
    return _fit(text, MAX_BYTES)


def parse(text):
    """{key: text} for SECTIONS plus 'corrections', from a file written by render; other text is ignored."""
    headings = {heading: key for key, heading, _, _ in SECTIONS}
    sections, current = {}, None
    for line in str(text or '').splitlines():
        if line in headings or line == _CORRECTIONS:
            current = headings.get(line, 'corrections')
            sections[current] = []
        elif current:
            sections[current].append(line)
    parsed = {key: '\n'.join(sections.get(key, [])).strip() for key in headings.values()}
    parsed['corrections'] = [line[2:].strip() for line in sections.get('corrections', []) if line.startswith('- ')]
    return parsed


def follow_up(request):
    """The person's last reply in a continued request (developer_intent.FOLLOW_LABEL), or None."""
    from developer_intent import FOLLOW_LABEL
    if FOLLOW_LABEL not in str(request):
        return None
    return str(request).rsplit(FOLLOW_LABEL, 1)[1].strip() or None


def with_correction(text, reply, today=None):
    """The file with the person's reply appended, unless it is already the last correction."""
    parsed = parse(text)
    corrections = parsed.pop('corrections')
    entry = f'{(today or date.today()).isoformat()}: {_one_line(reply, CORRECTION_CHARS)}'
    last = corrections[-1] if corrections else ''
    if last.split(': ', 1)[-1] != entry.split(': ', 1)[-1]:
        corrections.append(entry)
    return render(parsed, corrections)


# The person's preferences -------------------------------------------------

def derive_preferences(language, previous=None):
    """Most recent language wins; formats follow it. No model call."""
    language = language or (previous or {}).get('language')
    return {'language': language, **FORMATS.get(language, {})} if language else {}


def read_preferences(path):
    """{} when missing, a link, too large or damaged."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return {}
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PREFERENCES_BYTES:
            return {}
        with os.fdopen(fd, 'rb', closefd=False) as handle:
            value = json.loads(handle.read(MAX_PREFERENCES_BYTES + 1))
    except (OSError, ValueError):
        return {}
    finally:
        os.close(fd)
    if not isinstance(value, dict):
        return {}
    return {key: _one_line(value[key], 60) for key in ('language', 'numbers', 'dates')
            if isinstance(value.get(key), str) and value[key].strip()}


def write_preferences(path, value):
    """Atomic private write; an existing link at the path is refused (OSError), never followed."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    if len(payload) > MAX_PREFERENCES_BYTES:
        raise ValueError('preferences_too_large')
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError('unsafe_preferences_path')
    except FileNotFoundError:
        pass
    temporary = f'{path}.{os.getpid()}.tmp'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(payload)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def preferences_block(value):
    """One line for the opening, only for formats the host knows; the language has its own block."""
    known = [f'numbers with a {value["numbers"]}' if value.get('numbers') else '',
             f'dates as {value["dates"]}' if value.get('dates') else '']
    known = [item for item in known if item]
    if not known:
        return None
    return ('<preferences>What the program shows the person uses ' + ' and '.join(known)
            + ', unless the request fixes another format. Input files may use any format.</preferences>')
