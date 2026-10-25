"""shim.py with the portable_verification port registered (until specs/ holds it).

    cd tests && EARENDEL_CORE_BRIDGE=<target>/release/earendel-verify-bridge HOME=<scratch>/home \\
        EARENDEL_AGENT_OFF=1 PYTHONDONTWRITEBYTECODE=1 <python> -B rust_port/verify/run_shim.py --count \\
        --port portable_verification test_portable_verification test_extended_verification ...

Adds SPEC from verify/spec.py to PORTED, installs the Runner/Backend method proxies right after
the module functions, and prints the method call counts next to shim.py's.
"""
import atexit
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import ported  # noqa: E402
import shim  # noqa: E402

_spec = importlib.util.spec_from_file_location('rust_port_spec_portable_verification', HERE / 'spec.py')
spec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spec)
ported.PORTED['portable_verification'] = spec.SPEC
shim.PORTED['portable_verification'] = spec.SPEC

_install = shim.install


def install(names):
    replaced = _install(names)
    if 'portable_verification' in names:
        spec.install_classes()
    return replaced


shim.install = install

if '--count' in sys.argv:
    atexit.register(lambda: [print(f'{n:7d}  portable_verification.{name} (method)') for name, n in sorted(spec.CALLS.items())
                             if name.startswith(('runner_', 'backend_', 'row'))])

if __name__ == '__main__':
    sys.exit(shim.main())
