#!/usr/bin/env python3
"""Put the pinned speech-to-text model beside the bundled chat (Resources/whisper/faster-whisper-base).

Open WebUI transcribes the microphone with faster-whisper. Its default model, "base", is downloaded
from Hugging Face on first use, which OFFLINE_MODE forbids, so the app ships the same model pinned
to one revision. host/crates/host/src/chat_server.rs points WHISPER_MODEL at this folder when its
model.bin is there, and hides the microphone otherwise.

    prepare_whisper_model.py --output DIR                 # download once into the cache, then copy
    prepare_whisper_model.py --output DIR --offline       # from the cache only (an offline kit)

Every file is checked against the size and SHA-256 pinned below before it is kept in the cache or
copied. The folder is built beside the output and renamed into place.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request

REPO = 'Systran/faster-whisper-base'
# huggingface.co/api/models/Systran/faster-whisper-base on 2026-10-29: the main revision; the
# model.bin digest is its LFS oid, the small files were hashed after download at this revision.
REVISION = 'ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66'
LICENSE = 'MIT'
PINNED = [
    {'file': 'config.json', 'bytes': 2309,
     'sha256': '56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a'},
    {'file': 'model.bin', 'bytes': 145217532,
     'sha256': 'd01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9'},
    {'file': 'tokenizer.json', 'bytes': 2203239,
     'sha256': 'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab'},
    {'file': 'vocabulary.txt', 'bytes': 459861,
     'sha256': '34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913'},
]
FILES = PINNED
CACHE = Path.home() / 'Library/Caches/Earendel/whisper' / REVISION
LICENSE_TEXT = f"""faster-whisper-base ({REPO}, revision {REVISION})
CTranslate2 conversion of OpenAI's Whisper "base" model.
License: MIT, as stated by the model card at https://huggingface.co/{REPO}
and by OpenAI's Whisper repository (https://github.com/openai/whisper/blob/main/LICENSE).
"""


class ModelError(Exception):
    pass


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def fetch(url, dest):
    with urllib.request.urlopen(url, timeout=60) as response, open(dest, 'wb') as out:
        shutil.copyfileobj(response, out, 1 << 20)


def matches(path, row):
    return path.is_file() and path.stat().st_size == row['bytes'] and digest(path) == row['sha256']


def cached(row, cache, offline):
    """The verified file in the cache, downloading it first unless offline."""
    path = cache / row['file']
    if matches(path, row):
        return path
    if offline:
        raise ModelError(f"{row['file']} is not in {cache} (offline)")
    cache.mkdir(parents=True, exist_ok=True)
    partial = cache / (row['file'] + '.partial')
    fetch(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{row['file']}", partial)
    if not matches(partial, row):
        partial.unlink(missing_ok=True)
        raise ModelError(f"{row['file']} does not match its pinned size and SHA-256")
    partial.replace(path)
    return path


def prepare(output, cache=CACHE, offline=False):
    output = Path(output)
    sources = [(row, cached(row, Path(cache), offline)) for row in FILES]
    output.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='.whisper-partial-', dir=output.parent))
    try:
        for row, source in sources:
            shutil.copyfile(source, work / row['file'])
            if not matches(work / row['file'], row):
                raise ModelError(f"{row['file']} changed while copying")
        (work / 'LICENSE.txt').write_text(LICENSE_TEXT)
        if output.exists():
            old = output.with_name(output.name + '.old')
            output.rename(old)
            work.rename(output)
            shutil.rmtree(old)
        else:
            work.rename(output)
    finally:
        if work.exists():
            shutil.rmtree(work)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True)
    parser.add_argument('--cache', default=str(CACHE))
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args(argv)
    try:
        path = prepare(args.output, args.cache, args.offline)
    except (ModelError, OSError) as error:
        print(f'whisper model: {error}', file=sys.stderr)
        return 1
    print(f'whisper model: {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
