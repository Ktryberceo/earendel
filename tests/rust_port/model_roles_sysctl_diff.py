"""Differential: model_roles' sysctl reads, Rust's direct `sysctlbyname` against `sysctl -n` on this Mac.

    cd tests && HOME=<scratch>/home EARENDEL_TEST_ISOLATION=1 EARENDEL_CORE_BRIDGE=<target>/release/earendel-core-bridge \
        <app python3.12> -B rust_port/model_roles_sysctl_diff.py

Read only: `sysctl -n NAME` and `sysctlbyname(name, buf, &len, NULL, 0)`; nothing writes a sysctl.
Compared: each name as `this_mac`'s helper reads it (`int(sysctl -n NAME) or 0`), the whole
`this_mac()` table, and `this_mac()` with `subprocess.check_output` replaced by fakes (the way a
Python test would inject values), which Rust must call with Python's own argv.
"""
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'scripts'))

import bridge  # noqa: E402
import model_roles  # noqa: E402
from specs import model_roles as spec  # noqa: E402

PYTHON_THIS_MAC = model_roles.this_mac
NAMES = ['hw.memsize', 'iogpu.wired_limit_mb', 'hw.ncpu', 'hw.pagesize', 'hw.physicalcpu', 'kern.maxproc',
         'hw.cpufrequency', 'earendel.no.such.name', 'kern.osrelease']


def python_sysctl(name):
    """The helper inside `this_mac`, verbatim."""
    try:
        return int(subprocess.check_output(["sysctl", "-n", name], text=True, timeout=5).strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def rust_this_mac():
    params = {}
    spec._hook(model_roles, params)
    return spec.SPEC['results']['this_mac'](bridge.shared().call('model_roles.this_mac', params, {}))


def fake_check_output(values, calls):
    def check_output(argv, **kwargs):
        calls.append((list(argv), kwargs))
        value = values[argv[-1]]
        if isinstance(value, BaseException):
            raise value
        return value
    return check_output


INJECTED = [
    {'hw.memsize': f'{64 * 1024 ** 3}\n', 'iogpu.wired_limit_mb': '0\n'},
    {'hw.memsize': f'{128 * 1024 ** 3}\n', 'iogpu.wired_limit_mb': f'{100 * 1024}\n'},
    {'hw.memsize': f'{36 * 1024 ** 3}\n', 'iogpu.wired_limit_mb': ''},
    {'hw.memsize': f'{16 * 1024 ** 3}', 'iogpu.wired_limit_mb': 'garbage'},
    {'hw.memsize': subprocess.CalledProcessError(1, ['sysctl']), 'iogpu.wired_limit_mb': '0'},
    {'hw.memsize': f' {96 * 1024 ** 3} ', 'iogpu.wired_limit_mb': subprocess.TimeoutExpired('sysctl', 5)},
    {'hw.memsize': f'{192 * 1024 ** 3}', 'iogpu.wired_limit_mb': FileNotFoundError(2, 'No such file')},
]


def main():
    cases = differences = 0
    for name in NAMES:
        py = python_sysctl(name)
        raw = bridge.shared().call('model_roles.read_sysctl', {'name': name}, {})['result']
        rust = raw or 0
        cases += 1
        same = py == rust
        differences += not same
        print(f"{'same' if same else 'DIFF'}  {name}: sysctl -n {py}, sysctlbyname {raw}")
    py, rust = PYTHON_THIS_MAC(), rust_this_mac()
    cases += 1
    differences += py != rust
    print(f"{'same' if py == rust else 'DIFF'}  this_mac(): ram {py['ram_gib']} GiB, budget {py['gpu_budget_gib']} GiB, roles {py['roles']}")
    if py != rust:
        print('   python:', py, '\n   rust:  ', rust)
    for values in INJECTED:
        py_calls, rust_calls = [], []
        with patch.object(subprocess, 'check_output', fake_check_output(values, py_calls)):
            py = PYTHON_THIS_MAC()
        with patch.object(subprocess, 'check_output', fake_check_output(values, rust_calls)):
            rust = rust_this_mac()
        cases += 1
        same = py == rust and py_calls == rust_calls
        differences += not same
        print(f"{'same' if same else 'DIFF'}  injected {values}: budget {py['gpu_budget_gib']}, roles {py['roles']}")
        if not same:
            print('   python:', py, py_calls, '\n   rust:  ', rust, rust_calls)
    print(f'{cases} cases, {differences} differences')
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main())
