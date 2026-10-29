"""Run unchanged Python test modules with ported host functions replaced by their Rust versions.

    cd tests && python3 rust_port/shim.py --port developer_intent test_developer_intent test_chat_agent

Each ported function becomes a proxy that binds its Python signature, sends the arguments (and
the module globals it reads) to earendel-core-bridge and returns the Rust result. Every module
that imported the function by name gets the proxy too. A call whose arguments cannot be sent as
JSON is an error, never a silent fallback to Python: the run must exercise the Rust code.

`--count` prints how many times each proxy was called, so a port with an unused proxy is visible.
"""
import argparse
import asyncio
import collections
import importlib
import inspect
import json
import os
from pathlib import Path
import sys
import threading
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import bridge  # noqa: E402
from ported import PORTED  # noqa: E402

# Test isolation for the Rust code this runs (LEARNINGS 2026-10-27): Rust cannot see that a
# unittest process drives it, so the variable is its signal; the bridge inherits it.
os.environ.setdefault('EARENDEL_TEST_ISOLATION', '1')

CALLS = collections.Counter()


def _proxy(module, name, original, spec):
    signature = inspect.signature(original)
    hooks = spec.get('hooks', {}).get(name)
    convert = spec.get('results', {}).get(name)
    rust_name = f"{spec.get('rust', module.__name__)}.{name}"

    def proxy(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        if hooks:
            hooks(module, params)
        state = {key: getattr(module, key) for key in spec.get('state', ())}
        CALLS[rust_name] += 1
        if not spec.get('handles'):
            try:
                json.dumps(params, ensure_ascii=False)
            except (TypeError, ValueError) as error:
                raise TypeError(f'{rust_name}: arguments are not JSON ({error})') from None
        result = bridge.shared().call(rust_name, params, state)
        if not convert:
            return result
        # A converter with two parameters also gets the caller's own argument objects, so a
        # function that mutates its arguments in Python can write Rust's result back into them.
        if len(inspect.signature(convert).parameters) >= 2:
            return convert(result, bound.arguments)
        return convert(result)

    if inspect.iscoroutinefunction(original):
        # The Rust side may do real I/O against servers this event loop runs (fake Ollama):
        # call it from a thread, with its own bridge process, so the loop keeps serving.
        sync_proxy = proxy

        async def proxy(*args, **kwargs):  # noqa: F811
            loop = asyncio.get_running_loop()
            cancel = threading.Event()

            def in_thread():
                bridge.use_loop(loop)
                bridge.use_cancel(cancel)
                return sync_proxy(*args, **kwargs)

            # A cancelled caller must stop the Rust call, as cancelling the Python coroutine
            # would: the worker is shielded, the event set, and Rust's partial metrics kept.
            work = asyncio.ensure_future(asyncio.to_thread(in_thread))
            try:
                return await asyncio.shield(work)
            except asyncio.CancelledError as cancelled:
                cancel.set()
                await asyncio.wait({work}, timeout=10)
                if work.done() and not work.cancelled() and work.exception() is None \
                        and name in spec.get('returns_on_cancel', ()):
                    return work.result()  # the Python function catches CancelledError and returns
                if work.done():
                    try:
                        outcome = work.exception()
                    except asyncio.CancelledError as raised:
                        outcome = raised
                    if outcome is not None and hasattr(outcome, 'metrics'):
                        cancelled.metrics = outcome.metrics
                raise

    proxy.__name__ = name
    proxy.__wrapped_python__ = original
    return proxy


def install(names):
    replaced = {}
    for module_name in names:
        spec = PORTED[module_name]
        module = importlib.import_module(spec.get('module', module_name))
        for name in spec['functions']:
            original = getattr(module, name)
            if hasattr(original, '__wrapped_python__'):
                continue
            proxy = _proxy(module, name, original, spec)
            setattr(module, name, proxy)
            replaced[id(original)] = proxy
    return replaced


def rebind(replaced):
    """Modules that did `from x import f` hold the original object: give them the proxy."""
    for module in list(sys.modules.values()):
        namespace = getattr(module, '__dict__', None)
        if not namespace or getattr(module, '__name__', '').startswith(('unittest', 'json', 'importlib')):
            continue
        for key, value in list(namespace.items()):
            proxy = replaced.get(id(value))
            if proxy is not None:
                namespace[key] = proxy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', action='append', required=True, help='ported module to replace')
    parser.add_argument('--count', action='store_true')
    parser.add_argument('tests', nargs='+')
    args = parser.parse_args()
    replaced = install(args.port)
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for name in args.tests:
        module = importlib.import_module(name)
        rebind(replaced)
        suite.addTests(loader.loadTestsFromModule(module))
    rebind(replaced)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if args.count:
        for name in sorted({f"{PORTED[m].get('rust', PORTED[m].get('module', m))}.{f}"
                            for m in args.port for f in PORTED[m]['functions']}):
            print(f'{CALLS[name]:7d}  {name}')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
