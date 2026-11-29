"""Print the hashed bench shingles the app bundles (build-mac-app.sh writes them to bench_shingles.json).

Learned skills refuse bench task text; the app carries only hashes of it (M1.24). Each hash is the
first 16 hex digits of the SHA-256 of a 6-word run of a bench request (bench/tasks/*/request.txt,
never bench/gate/). The Rust host reads the file (earendel_core::developer_skill_learning, same
words, runs and hashes); this script is the build's copy of the frozen Python host's
`developer_skill_learning.py bench-shingles`, with the same output byte for byte.

    python3 scripts/bench_shingles.py > bench_shingles.json
"""
import hashlib
import json
from pathlib import Path
import re

SHINGLE = 6


def _words(text):
    return re.findall(r'[^\W_]+', str(text).lower())


def _shingles(text, size=SHINGLE):
    words = _words(text)
    return {tuple(words[index:index + size]) for index in range(max(0, len(words) - size + 1))}


def _hashed(shingles):
    return {hashlib.sha256(' '.join(shingle).encode()).hexdigest()[:16] for shingle in shingles}


def bench_texts(root=None):
    """Every bench task request (never bench/gate/, which only the human test gate opens)."""
    root = Path(root) if root else Path(__file__).resolve().parents[1]
    return [path.read_text(encoding='utf-8') for path in sorted((root / 'bench' / 'tasks').glob('*/request.txt'))]


def bench_shingles(root=None):
    texts = bench_texts(root)
    return set().union(*(_hashed(_shingles(text)) for text in texts)) if texts else set()


if __name__ == '__main__':
    print(json.dumps(sorted(bench_shingles())))
