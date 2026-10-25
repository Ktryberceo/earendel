"""Differential test of developer_skills: Python vs Rust on the real folder and a scratch one.

index() and read(name) on scripts/developer-skills (every name, path tricks, non-str names,
long and non-ASCII names for the error's repr), then on a temporary folder with CRLF and CR
line endings, symlinks, uppercase, dotted and invalid-description files.

    python3 tests/rust_port/developer_skills_diff.py

Exit 1 on any difference.
"""
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import shim  # noqa: E402
import developer_skills as skills  # noqa: E402

NAMES = ['no-such-skill', '', '../AGENTS', 'debugging/../debugging', '/etc/passwd', 'debugging.md', 'DEBUGGING',
         ' debugging', 'debugging\x00', '..', '.', '~', None, 3, 2.5, True, ['debugging'], {'a': 1}, ('x',), b'debugging',
         'é' * 100, "it's", 'say "hi"', 'tab\tnew\nline\x7f\x85​\U0001fa90', '\ud800', 'crlf', 'cr', 'good-one',
         'Upper', 'link', 'a.b']


def outcome(fn, *args):
    try:
        return ('ok', repr(fn(*args)))
    except Exception as error:  # noqa: BLE001
        return ('raise', type(error).__name__, str(error))


def run(names):
    return [outcome(skills.index)] + [outcome(skills.read, name) for name in names]


def scratch(folder):
    (folder / 'crlf.md').write_bytes(b'description: windows endings  \r\nbody\r\n')
    (folder / 'cr.md').write_bytes(b'description: old mac\rbody\r')
    (folder / 'good-one.md').write_text('description: fine\nbody\n', encoding='utf-8')
    (folder / 'Upper.md').write_text('description: ignored\n', encoding='utf-8')
    (folder / 'a.b.md').write_text('description: ignored\n', encoding='utf-8')
    (folder / 'link.md').symlink_to(folder / 'good-one.md')
    (folder / 'dir.md').mkdir()


def main():
    names = NAMES + [path.stem for path in sorted(skills.SKILLS_DIR.glob('*.md'))]
    python = run(names)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        scratch(folder)
        original, skills.SKILLS_DIR = skills.SKILLS_DIR, folder
        python += run(names)
        (folder / 'bad.md').write_text('no description\n', encoding='utf-8')
        python += run(['bad'])
        (folder / 'bad.md').unlink()
        skills.SKILLS_DIR = original
        shim.install(['developer_skills'])
        rust = run(names)
        skills.SKILLS_DIR = folder
        rust += run(names)
        (folder / 'bad.md').write_text('no description\n', encoding='utf-8')
        rust += run(['bad'])
        skills.SKILLS_DIR = original
    differences = [(i, p, r) for i, (p, r) in enumerate(zip(python, rust)) if p != r]
    for item in differences[:10]:
        print('DIFF', repr(item)[:600])
    print(f'{len(python)} cases, {len(differences)} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
