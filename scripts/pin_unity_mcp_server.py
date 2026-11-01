"""Pins the Python packages of MCP for Unity's server (CoplayDev/unity-mcp) for Earendel's Python.

Reads the project's own `Server/uv.lock` at the pinned tag, keeps the packages the server needs at
run time (not `dev`) on this Mac (CPython 3.12, macOS, arm64), picks one wheel for each, and writes
them with their SHA-256 to `host/crates/host/src/connectors/unity_pins.json`; the server's own wheel
comes from PyPI. The host downloads exactly these files and checks each digest (desktop.rs).

    python3 scripts/pin_unity_mcp_server.py <unity-mcp-10.3.0/Server/uv.lock> [out.json]

Only the lock file is read: nothing from the downloaded project runs. Python ≥ 3.11 (tomllib).
"""
import json
import operator
import re
import sys
import tomllib
import urllib.request
from pathlib import Path

SERVER = 'mcpforunityserver'
VERSION = '10.3.0'
TAG_COMMIT = 'aa5fc638d623f56178d50329d9ad8c541a57fe66'
# Earendel's Python (scripts/bundle-python.sh): python-build-standalone 3.12.14, arm64.
ENV = {'python_full_version': (3, 12, 14), 'python_version': (3, 12), 'sys_platform': 'darwin',
       'platform_system': 'Darwin', 'platform_machine': 'arm64', 'implementation_name': 'cpython',
       'platform_python_implementation': 'CPython', 'os_name': 'posix', 'extra': ''}
OUT = Path(__file__).resolve().parents[1] / 'host/crates/host/src/connectors/unity_pins.json'


def version_tuple(text):
    return tuple(int(p) for p in re.findall(r'\d+', text))


OPS = {'==': operator.eq, '!=': operator.ne, '<=': operator.le, '>=': operator.ge, '<': operator.lt, '>': operator.gt}


def marker_true(marker):
    """The subset of PEP 508 markers uv writes in this lock: comparisons joined by and/or."""
    def compare(match):
        name, op, value = match.group(1), match.group(2), match.group(3)
        have = ENV[name]
        if isinstance(have, tuple):
            if value.endswith('.*'):
                want = version_tuple(value[:-2])
                result = have[:len(want)] == want
                return str(result if op == '==' else not result)
            want = version_tuple(value)
            have = have[:max(len(want), 1)] if name == 'python_version' else have
            return str(OPS[op](have, want))
        return str(OPS[op](have, value))
    expression = re.sub(r"(\w+)\s*(==|!=|<=|>=|<|>)\s*'([^']*)'", compare, marker)
    if not re.fullmatch(r'[\sA-Za-z()]*', expression.replace('True', '').replace('False', '')):
        raise SystemExit(f'unexpected marker: {marker}')
    # Only True, False, and, or, not and parentheses are left (checked above): no name, no call.
    return eval(expression, {'__builtins__': {}}, {})


def wheel_fits(filename):
    tags = filename[:-4].split('-')[-3:]
    py, abi, plat = tags
    if plat == 'any':
        return 'py3' in py.split('.') or 'py2.py3' == py
    if not plat.startswith('macosx_') or not ('arm64' in plat or 'universal2' in plat):
        return False
    if abi == 'cp312':
        return True
    if abi == 'abi3':
        return any(p.startswith('cp3') and int(p[3:]) <= 12 for p in py.split('.'))
    return False


def main():
    lock = tomllib.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    packages = {p['name']: p for p in lock['package']}
    needed, queue = {}, [SERVER]
    while queue:
        name = queue.pop()
        for dep in packages[name].get('dependencies', []):
            if 'marker' in dep and not marker_true(dep['marker']):
                continue
            if dep['name'] not in needed:
                needed[dep['name']] = dep.get('extra', [])
                queue.append(dep['name'])
            for extra in dep.get('extra', []):
                for sub in packages[dep['name']].get('optional-dependencies', {}).get(extra, []):
                    if 'marker' in sub and not marker_true(sub['marker']):
                        continue
                    if sub['name'] not in needed:
                        needed[sub['name']] = []
                        queue.append(sub['name'])
    pins = []
    for name in sorted(needed):
        package = packages[name]
        wheels = [w for w in package.get('wheels', []) if wheel_fits(w['url'].rsplit('/', 1)[1])]
        if not wheels:
            raise SystemExit(f'no wheel for {name} {package["version"]} on this Mac')
        # Prefer a pure wheel, then the newest macOS build.
        wheels.sort(key=lambda w: (not w['url'].endswith('-any.whl'), w['url']))
        chosen = wheels[0]
        pins.append({'name': name, 'version': package['version'], 'url': chosen['url'],
                     'sha256': chosen['hash'].removeprefix('sha256:'), 'size': chosen.get('size')})
    with urllib.request.urlopen(f'https://pypi.org/pypi/{SERVER}/{VERSION}/json', timeout=30) as response:
        release = json.load(response)
    wheel = next(f for f in release['urls'] if f['filename'].endswith('-py3-none-any.whl'))
    server = {'name': SERVER, 'version': VERSION, 'url': wheel['url'], 'sha256': wheel['digests']['sha256'], 'size': wheel['size']}
    document = {'server': server, 'tag_commit': TAG_COMMIT, 'python': '3.12 arm64', 'packages': pins}
    out.write_text(json.dumps(document, indent=1) + '\n')
    print(f'{len(pins)} packages, {sum(p["size"] or 0 for p in pins) / 1e6:.1f} MB -> {out}')


if __name__ == '__main__':
    main()
