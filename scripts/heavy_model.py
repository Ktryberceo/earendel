"""Read-only Heavy availability and cross-process ownership of its optional pull.

No inference, model removal, automatic pull or warm operation lives here.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import shutil
import time
import urllib.request

import resident_model as resident

MODEL = resident.CHAT_MODELS[2]
MANIFEST_URL = 'https://registry.ollama.ai/v2/library/qwen3.6/manifests/35b-coding'
# Earendel's explicit disk safety margin, not a measured model requirement.
RESERVE_BYTES = 5_000_000_000


def directory():
    return resident.support_dir()


def inventory():
    with urllib.request.urlopen(resident.OLLAMA_URL + '/api/tags', timeout=5) as response:
        data = json.load(response)
    models = data.get('models')
    if not isinstance(models, list):
        raise ValueError('Inventory unavailable')
    return {item['name']: item for item in models if isinstance(item, dict) and item.get('name')}


def read_state():
    try:
        value = json.loads((directory() / 'heavy-download.json').read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(phase, message='', detail='', percent=None):
    path = directory() / 'heavy-download.json'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(phase=phase, message=message, detail=detail,
                                    percent=percent, at=time.time())))
    temp.chmod(0o600)
    temp.replace(path)


@contextlib.contextmanager
def ownership():
    # Never unlink the lock: waiters must always use the same inode.
    with (directory() / 'heavy-download.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Download di Arc Heavy già in corso in un’altra finestra.') from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def busy():
    try:
        with ownership():
            return False
    except RuntimeError:
        return True


def disk_location():
    # Match Ollama's configured storage when explicitly supplied. The native
    # default uses ~/.ollama/models; a custom daemon path cannot be inferred.
    path = Path(os.environ.get('OLLAMA_MODELS', str(Path.home() / '.ollama/models'))).expanduser()
    while not path.exists():
        path = path.parent
    return path


def download_metadata():
    request = urllib.request.Request(MANIFEST_URL, headers={'Accept': 'application/vnd.docker.distribution.manifest.v2+json'})
    with urllib.request.urlopen(request, timeout=15) as response:
        manifest = json.load(response)
    parts = [manifest.get('config', {}), *manifest.get('layers', [])]
    if len(parts) < 2 or any(not isinstance(p.get('size'), int) or p['size'] < 0 for p in parts):
        raise ValueError('Dimensione del download non disponibile.')
    size = sum(p['size'] for p in parts)
    if size <= 0:
        raise ValueError('Dimensione del download non disponibile.')
    return dict(download_bytes=size, reserve_bytes=RESERVE_BYTES,
                required_free_bytes=size + RESERVE_BYTES, size_source=MANIFEST_URL,
                free_bytes=shutil.disk_usage(disk_location()).free)


def status(details=False):
    result = dict(model=MODEL, state='unknown', installed=None, busy=busy())
    saved = read_state()
    try:
        item = inventory().get(MODEL)
        result['installed'] = item is not None
        if item:
            result.update(state='installed', installed_bytes=item.get('size'))
            try:
                if MODEL in resident.loaded_names():
                    result['state'] = 'ready'
            except Exception:
                pass  # Installed is observed; residency is not.
        elif result['busy']:
            result.update(state='downloading', detail=saved.get('detail', ''), percent=saved.get('percent'))
        else:
            phase = saved.get('phase')
            result['state'] = 'error' if phase == 'error' else ('interrupted' if phase in ('downloading', 'checking') else 'absent')
            if result['state'] in ('error', 'interrupted'):
                result['detail'] = saved.get('detail', '')
    except Exception:
        result['detail'] = 'Inventario non disponibile. Controlla Ollama e riprova.'
    if details and result['installed'] is False:
        try:
            result.update(download_metadata())
        except Exception:
            result['size_error'] = 'Dimensione non disponibile: riconnettiti e riprova. Nessun download avviato.'
    return result
