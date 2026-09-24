"""Installer I/O: resumable downloads and binary/XML DMG property lists."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


def progress(message, detail='', percent=None):
    print('EARENDEL_SETUP ' + json.dumps(dict(stage=os.environ.get('EARENDEL_STAGE', 'check'),
          phase='downloading', message=message, detail=detail, percent=percent)), flush=True)


def mount_point(data):
    # Binary plists seek internally. Bytes work for XML and binary; stdin does not.
    result = plistlib.loads(data)
    return next((e['mount-point'] for e in result.get('system-entities', []) if 'mount-point' in e), '')


def mount(dmg):
    directory = tempfile.mkdtemp(prefix='Earendel-mount-')
    result = subprocess.run(['hdiutil', 'attach', '-nobrowse', '-readonly', '-plist',
                             '-mountpoint', directory, str(dmg)], capture_output=True)
    try:
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors='replace').strip())
        actual = mount_point(result.stdout)
        if not actual or Path(actual).resolve() != Path(directory).resolve() or not Path(actual).is_dir():
            raise RuntimeError('Il volume montato non corrisponde alla cartella di installazione.')
        return actual
    except Exception:
        # Only detach the mount point allocated by this attempt, never other volumes.
        subprocess.run(['hdiutil', 'detach', directory], capture_output=True)
        try: Path(directory).rmdir()
        except OSError: pass
        raise


def download(url, destination):
    destination = Path(destination)
    if destination.is_file():
        progress('File di installazione già scaricato.', 'Verifico e apro il pacchetto.', 100)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + '.partial')
    metadata = destination.with_suffix(destination.suffix + '.transfer.json')
    offset = partial.stat().st_size if partial.exists() else 0
    headers = {}
    if offset:
        headers['Range'] = f'bytes={offset}-'
        try:
            previous = json.loads(metadata.read_text())
            if previous.get('validator'):
                headers['If-Range'] = previous['validator']
        except (OSError, ValueError):
            pass
    try:
        response = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)
    except urllib.error.HTTPError as error:
        if error.code == 416 and error.headers.get('Content-Range') == f'bytes */{offset}':
            partial.replace(destination)
            progress('Download completato.', 'Il file viene riutilizzato.', 100)
            return
        raise
    with response:
        if response.status != 206:
            offset = 0  # Server ignored Range or the artifact changed: replace our partial only.
        elif not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
            raise RuntimeError('Il server ha restituito una parte inattesa del download.')
        length = int(response.headers.get('Content-Length', '0'))
        total = offset + length if length else 0
        validator = response.headers.get('ETag') or response.headers.get('Last-Modified')
        metadata.write_text(json.dumps({'validator': validator}))
        received, began, last = offset, time.monotonic(), 0.0
        with partial.open('ab' if offset else 'wb') as out:
            while chunk := response.read(256 * 1024):
                out.write(chunk)
                received += len(chunk)
                now = time.monotonic()
                if now - last >= 0.4:
                    rate = (received - offset) / max(now - began, 0.001)
                    size = f'{received / 1e6:.1f}' + (f' / {total / 1e6:.1f} MB' if total else ' MB')
                    progress('Scarico ' + destination.stem + '…', f'{size} · {rate / 1e6:.1f} MB/s',
                             min(100, received * 100 / total) if total else None)
                    last = now
        if total and received != total:
            raise RuntimeError('Download incompleto. Riprova per riprenderlo.')
    partial.replace(destination)
    progress('Download completato.', 'Apro il pacchetto di installazione.', 100)


if __name__ == '__main__':
    try:
        if sys.argv[1] == 'mount':
            print(mount(Path(sys.argv[2])))
        elif sys.argv[1] == 'download':
            download(sys.argv[2], sys.argv[3])
        else:
            raise ValueError('Comando di installazione sconosciuto')
    except Exception as error:
        print(f'Installer: {error}', file=sys.stderr)
        raise SystemExit(1)
