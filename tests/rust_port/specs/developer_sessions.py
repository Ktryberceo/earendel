"""Bridge spec for developer_sessions.handle_control (host/crates/host/src/developer_sessions/).

The request context travels as references of one codec per call (tests/rust_port/jobs/adapter.py)
with an adapter: `loop`, `reader`, `writer`, `rest`, the caller's cancellation event and
`developer_sessions.sessions` as installed at call time (the tests patch it to return their
controller). Rust calls them where the Python code does: auth exchange, body, admission lock
(released on the event loop through `_Aio.release`), turns, `sessions()` and the controller's
methods (so `patch.object(controller, ...)` replacements are reached), the reply.

`ProjectSessions` itself is a proxy class (tests/rust_port/sessions/proxy.py), installed by
tests/rust_port/sessions/run_tests.py, which runs the unchanged test modules listed here.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'jobs'))
import adapter as ad  # noqa: E402
import bridge  # noqa: E402


class _Aio:
    """asyncio.Lock.release belongs on the loop thread; the adapter awaits this there."""

    async def release(self, lock):
        lock.release()


_AIO = _Aio()


def _hook(module, params):
    codec = ad.Codec()
    cancel = bridge.cancel_event()
    objects = {'adapter': ad.Adapter(codec), 'loop': codec.encode(params['loop']),
               'reader': codec.encode(params['reader']), 'writer': codec.encode(params['writer']),
               'rest': codec.encode(params['rest']), 'aio': codec.encode(_AIO), 'list': codec.encode(list),
               'sessions': codec.encode(module.sessions),
               'cancel': None if cancel is None else codec.encode(cancel)}
    headers = codec.encode(params['headers'])
    method, route = params['method'], params['route']
    params.clear()
    params.update({'method': method, 'route': route, 'headers': headers, '__objects__': objects})


def _result(value, arguments):
    # Errors carry the id of the original Python exception (re-raised unchanged) or are rebuilt.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sessions'))
    import sessions_proxy
    return sessions_proxy.result(ad.Codec(), value)


SPEC = {
    'module': 'developer_sessions',
    'functions': ['handle_control'],
    'handles': True,
    'hooks': {'handle_control': _hook},
    'results': {'handle_control': _result},
    'tests': ['test_developer_sessions', 'test_developer_data_sessions', 'test_rea_runtime',
              'test_rea_generation_options', 'test_developer_migration_runtime'],
}
