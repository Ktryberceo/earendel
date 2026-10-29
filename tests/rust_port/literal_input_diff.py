"""Differential: literal_input in Python vs Rust (host/crates/host/src/literal_input.rs).

The audited Open WebUI chunk (BCYN5LlE.js, sha256 9cda4840…) is not in the repository, so the
patch is compared on synthetic chunks with the module's SHA256 set to each chunk's own digest
(both sides read it as a module global): every replacement present 0, 1 or 2 times, mixed
Unicode, invalid UTF-8, plus the unpatched digest. `html` and `asset_path` on fuzzed inputs.

    EARENDEL_CORE_BRIDGE=… <app python3.12> -B tests/rust_port/literal_input_diff.py
"""
import hashlib
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
import bridge  # noqa: E402
import literal_input as li  # noqa: E402

FILLER = ['x', 'é', '\U0001f600', '/_app/immutable/', '/static/loader.js', 'g()({html:De', 'if(P()===""){', '\n', '```']


def rust(name, params, sha=li.SHA256):
    value = bridge.shared().call('literal_input.' + name, params, {'PREFIX': li.PREFIX, 'SHA256': sha})
    if 'raise' in value:
        return ('raise', value['raise']['kind'], value['raise']['message'])
    result = value['result']
    return ('ok', bytes.fromhex(result) if name != 'asset_path' else result)


def python(function, *args):
    try:
        return ('ok', function(*args))
    except Exception as error:  # noqa: BLE001 - compared by type and message
        return ('raise', type(error).__name__, str(error))


def main():
    rng = random.Random(1)
    cases = diffs = 0
    for _ in range(3000):
        parts = []
        for before, _after in li.REPLACEMENTS:
            parts.extend([before] * rng.choice([0, 1, 1, 1, 2]))
        parts.extend(rng.choice(FILLER) * rng.randrange(1, 4) for _ in range(rng.randrange(0, 8)))
        rng.shuffle(parts)
        payload = ''.join(parts).encode()
        if rng.random() < 0.05:
            payload += b'\xff'
        sha = hashlib.sha256(payload).hexdigest() if rng.random() < 0.9 else li.SHA256
        saved, li.SHA256 = li.SHA256, sha
        try:
            expected = python(li.patch_chunk, payload)
        finally:
            li.SHA256 = saved
        if expected[0] == 'raise' and expected[1] == 'UnicodeDecodeError':
            expected = ('raise', 'UnicodeDecodeError')
        got = rust('patch_chunk', {'payload': payload.hex()}, sha)
        if got[0] == 'raise' and got[1] == 'UnicodeDecodeError':
            got = ('raise', 'UnicodeDecodeError')
        cases += 1
        if expected != got:
            diffs += 1
            print('DIFF patch_chunk', payload[:200], expected[:2], got[:2])
        cases += 2
        if python(li.html, payload) != rust('html', {'payload': payload.hex()}):
            diffs += 1
            print('DIFF html', payload[:200])
        route = rng.choice(['', li.PREFIX, li.PREFIX + '/']) + rng.choice(['/_app/immutable/x.js', '/static/loader.js',
                                                                          '/static/loader.jsx', '/api/config', '/_app/immutable'])
        if python(li.asset_path, route) != rust('asset_path', {'route': route}):
            diffs += 1
            print('DIFF asset_path', route)
    print(f'literal_input: {cases} cases, {diffs} differences ({sys.version.split()[0]})')
    return 1 if diffs else 0


if __name__ == '__main__':
    sys.exit(main())
