"""The chat's lock without the distributions Earendel leaves out (build time only).

    python3 -I -B scripts/chat_requirements.py <requirements.txt> <exclude.txt>  > kept.txt

packaging/open-webui/requirements.txt stays the full hash-locked resolve of open-webui==0.11.4, so
it can be regenerated as its header says. packaging/open-webui/exclude.txt names, one per line with
the reason after `#`, the distributions the app does not ship; scripts/bundle-open-webui.sh installs
what this prints with `--require-hashes --no-deps`, so every wheel is still pinned by hash and
nothing excluded comes back as a dependency. A name that is not in the lock stops the build: an
exclusion that no longer matches anything is a mistake, not a no-op."""
import re
import sys


def normal(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def exclusions(text):
    """{name: reason} from exclude.txt; a line without a reason stops the build."""
    names = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        name, _, reason = line.partition('#')
        if not name.strip() or not reason.strip():
            raise SystemExit(f'exclude.txt:{number}: write the name, then "# why it is left out"')
        names[normal(name.strip())] = reason.strip()
    return names


def entries(text):
    """The lock as [(name, block)], each block the `name==version \\` line, its hashes and comments."""
    blocks, header = [], []
    for line in text.splitlines(keepends=True):
        match = re.match(r'^([A-Za-z0-9][A-Za-z0-9_.-]*)(\[[\w,]+\])?==', line)
        if match:
            blocks.append([normal(match.group(1)), line])
        elif blocks:
            blocks[-1][1] += line
        else:
            header.append(line)
    return ''.join(header), [(name, block) for name, block in blocks]


def kept(requirements, exclude):
    names = exclusions(exclude)
    header, blocks = entries(requirements)
    unknown = sorted(set(names) - {name for name, _ in blocks})
    if unknown:
        raise SystemExit(f'exclude.txt names distributions the lock does not have: {", ".join(unknown)}')
    return header + ''.join(block for name, block in blocks if name not in names)


if __name__ == '__main__':
    with open(sys.argv[1]) as r, open(sys.argv[2]) as e:
        sys.stdout.write(kept(r.read(), e.read()))
