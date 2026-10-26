#!/usr/bin/env python3
"""Community skills (agentskills.io / Hermes Agent SKILL.md) as quarantined candidates for Arc.

    python3 scripts/skill_candidates.py <skill-dir> --repo R --ref SHA --path P [--out DIR]

A candidate is never visible to Arc: developer_skills.py reads only scripts/developer-skills/.
This module converts one SKILL.md to Arc's format (first line `description: ...`), records where
it came from (repository, pinned ref, path, sha256, licence) and runs the blocking static checks.
A candidate that passes them is only *eligible*: it reaches Arc only through the verified
promotion rule (the affected bench subset with it does not score lower than without it,
AGENTS.md §3). Failing checks are recorded with the candidate, not hidden.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
BENCH_TASKS = ROOT / 'bench' / 'tasks'  # never bench/gate (AGENTS.md §4)
DEFAULT_OUT = ROOT / 'output' / 'skill-candidates'
LICENCES = {'MIT', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', '0BSD'}
MAX_LINES, MIN_LINES = 151, 60  # tests/test_developer_skills.py: readable in one call
MAX_DESCRIPTION = 200
SHINGLE = 8  # words; a shared 8-word run with a bench request means task content leaked
_NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
# Things Arc's sandbox does not have: network, package installs, other agents' tools.
_UNAVAILABLE = [
    (re.compile(r'\b(curl|wget)\b|https?://(?!localhost|127\.0\.0\.1)'), 'network'),
    (re.compile(r'\b(pip|pip3|uv|npm|pnpm|yarn|brew|apt|apt-get|cargo)\s+(install|add)\b'), 'package install'),
    (re.compile(r'\bgit\s+(clone|push|pull|fetch)\b|\bgh\s+\w+'), 'remote git'),
    (re.compile(r'\b(delegate_task|web_search|web_extract|browser_\w+|skill_view|skill_manage|'
                r'session_search|memory\(|todo_list|execute_code|tool_search)\b'), 'Hermes-only tool'),
]


class SkillError(ValueError):
    pass


def parse_skill(text):
    """(frontmatter dict of top-level scalar keys, body) from a SKILL.md; nested keys are ignored."""
    if not text.startswith('---\n'):
        raise SkillError('SKILL.md must start with YAML frontmatter')
    end = text.find('\n---', 4)
    if end < 0:
        raise SkillError('unterminated frontmatter')
    meta, lines = {}, text[4:end].split('\n')
    for index, line in enumerate(lines):
        match = re.match(r'([A-Za-z_][\w-]*):\s*(.*)$', line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value in ('>', '|', '>-', '|-'):  # folded or literal block scalar
            block = []
            for follow in lines[index + 1:]:
                if follow and not follow.startswith((' ', '\t')):
                    break
                block.append(follow.strip())
            value = ' '.join(part for part in block if part)
        meta[key] = value.strip('"\'')
    return meta, text[end + 4:].lstrip('\n')


def _normalise(text):
    """NFKC (folds fullwidth), drop format characters (zero-width, soft hyphen), casefold: text that
    reads the same compares the same (Rust session finding, 2026-10-26)."""
    text = unicodedata.normalize('NFKC', text)
    return ''.join(c for c in text if unicodedata.category(c) != 'Cf').casefold()


def _words(text):
    return re.findall(r'\w+', _normalise(text))


_JAPANESE = {'CJK', 'HIRAGANA', 'KATAKANA'}  # written together in one word, legitimately


def _script(char):
    name = unicodedata.name(char, '')
    script = name.split(' ', 1)[0] if char.isalpha() and name else None
    return 'CJK' if script in _JAPANESE else script


def mixed_script_words(text):
    """Words whose letters come from more than one script (e.g. Latin with Cyrillic look-alikes)."""
    return [word for word in _words(text) if len({_script(c) for c in word} - {None}) > 1]


def bench_shingles(tasks_dir=BENCH_TASKS):
    shingles = set()
    for request in sorted(tasks_dir.glob('*/request.txt')):
        words = _words(request.read_text(encoding='utf-8'))
        shingles.update(tuple(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1))
    return shingles


def check(meta, body, shingles):
    """Blocking problems, as short sentences; empty means eligible for promotion measurement."""
    problems = []
    name, description = meta.get('name', ''), meta.get('description', '')
    if not _NAME.fullmatch(name):
        problems.append(f'name {name[:40]!r} is not lowercase-with-dashes')
    if not description or len(description) > MAX_DESCRIPTION or '\n' in description:
        problems.append(f'description must be one line of 1-{MAX_DESCRIPTION} characters')
    if meta.get('license') not in LICENCES:
        problems.append(f'licence {meta.get("license")!r} is not in the AGPL-compatible allowlist')
    lines = body.count('\n') + 2  # plus the description line
    if not MIN_LINES <= lines <= MAX_LINES:
        problems.append(f'{lines} lines; Arc skills are {MIN_LINES}-{MAX_LINES} lines')
    for pattern, what in _UNAVAILABLE:
        found = pattern.search(_normalise(body))
        if found:
            problems.append(f'assumes {what} ({found.group(0)!r}), which Arc\'s sandbox does not have')
    mixed = mixed_script_words(body)
    if mixed:
        problems.append(f'{len(mixed)} words mix scripts (look-alike letters, e.g. {mixed[0]!r})')
    words = _words(body)
    leaked = next((' '.join(run) for run in (tuple(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1))
                   if run in shingles), None)
    if leaked:
        problems.append(f'shares text with a bench request ({leaked!r})')
    return problems


def import_skill(skill_dir, source, out=DEFAULT_OUT, shingles=None):
    """Writes out/<name>/{skill.md, provenance.json}; returns the provenance record."""
    original = (Path(skill_dir) / 'SKILL.md').read_bytes()
    meta, body = parse_skill(original.decode('utf-8'))
    problems = check(meta, body, bench_shingles() if shingles is None else shingles)
    name = meta.get('name', '')
    if not _NAME.fullmatch(name):
        raise SkillError(problems[0])
    record = {'name': name, 'source': source, 'sha256': hashlib.sha256(original).hexdigest(),
              'licence': meta.get('license'), 'author': meta.get('author'),
              'status': 'eligible' if not problems else 'rejected', 'problems': problems,
              'attribution': f'Adapted from {source.get("repo")} ({source.get("path")} at {source.get("ref")}), '
                             f'{meta.get("license")} licence.'}
    target = Path(out) / name
    target.mkdir(parents=True, exist_ok=True)
    (target / 'skill.md').write_text(f'description: {meta.get("description", "")}\n\n{body.rstrip()}\n\n'
                                     f'<!-- {record["attribution"]} -->\n', encoding='utf-8')
    (target / 'provenance.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('skill_dir', nargs='+')
    parser.add_argument('--repo', required=True)
    parser.add_argument('--ref', required=True, help='pinned commit or tag')
    parser.add_argument('--path', default='', help='path of the skill inside the repository (single skill)')
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    shingles = bench_shingles()
    for skill_dir in args.skill_dir:
        source = {'repo': args.repo, 'ref': args.ref, 'path': args.path or Path(skill_dir).name}
        record = import_skill(skill_dir, source, args.out, shingles)
        print(f'{record["status"]:9} {record["name"]}: ' + ('; '.join(record['problems']) or 'all checks passed'))


if __name__ == '__main__':
    sys.exit(main())
