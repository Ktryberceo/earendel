"""Bridge spec for developer_skill_learning (host/crates/core/src/developer_skill_learning.rs).

Values travel with the developer_context transport. What the Python module reads from its process
at call time travels as `_ctx` (`context()`): the environment (the bridge process has its own),
`Path.home()`, `skill_usage.DEFAULT_FILE`, `developer_settings.path()` (a test patches it), the
module's own `__file__` (a test patches it: the bundled bench_shingles.json), `SKILLS_DIR` and
today's date. A `bench_texts` a test replaced travels as a handle Rust calls where Python would.
drain's callables travel as handles: `is_idle` and `is_resident` (else the module's `resident`) as
they are; `generate` (else the default `chat_turn`) and the lease's `acquire` wrapped so that
cancelling the awaiting task cancels them, as it would cancel drain at that await: they then raise
CancelledError into Rust, which logs 'yielded' and returns the records (`returns_on_cancel`, as
Python returns them); Rust's own `asyncio.sleep` polls the same probe (`_cancelled`).
Sets travel as lists; paths come back as `Path`.
"""
import asyncio
import builtins
import datetime
import importlib.util
import inspect
import os
from pathlib import Path
import sys

_spec = importlib.util.spec_from_file_location('rust_port_transport_skill_learning',
                                               Path(__file__).with_name('developer_context.py'))
transport = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(transport)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402

ENV_DIR, ENV_SWITCH, ENV_CANDIDATES = 'EARENDEL_LEARNED_SKILLS_DIR', 'EARENDEL_SKILL_LEARNING', 'EARENDEL_CANDIDATE_SKILLS'
HANDLES = ('generate', 'is_idle', 'is_resident', 'lease')


def context(module=None, settings=False):
    """The `_ctx` every Rust function of the module (and developer_skills) reads."""
    import developer_skills
    import skill_usage
    if module is None:
        import developer_skill_learning as module
    path = None
    if settings:
        try:
            import developer_settings
            path = os.fspath(developer_settings.path())
        except (OSError, ValueError, ImportError):
            path = None
    return {'learned_dir': os.environ.get(ENV_DIR), 'candidates': os.environ.get(ENV_CANDIDATES, ''),
            'switch': os.environ.get(ENV_SWITCH, ''), 'home': os.fspath(Path.home()),
            'usage_default': os.fspath(skill_usage.DEFAULT_FILE), 'settings': path,
            'module_dir': os.fspath(Path(module.__file__).resolve().parent),
            'skills_dir': os.fspath(developer_skills.SKILLS_DIR), 'today': datetime.date.today().isoformat()}


def _cancellable(function):
    """`function` as a coroutine that the awaiting task's cancellation (bridge.cancel_event()) cancels."""
    event = bridge.cancel_event()

    async def call(*args, **kwargs):
        inner = asyncio.ensure_future(function(*args, **kwargs))
        while not inner.done():
            if event is not None and event.is_set():
                inner.cancel()
                try:
                    await inner
                except asyncio.CancelledError:
                    pass
                raise asyncio.CancelledError()
            await asyncio.wait({inner}, timeout=0.02)
        return inner.result()
    return call


class _Lease:
    """`async with lease`: acquire cancellable like the rest of drain's awaits, release as it is."""

    def __init__(self, lease):
        self.lease = lease

    async def acquire(self):
        return await _cancellable(self.lease.acquire)()

    def release(self):
        self.lease.release()


def _plain(value):
    if isinstance(value, (set, frozenset)):
        return [list(item) if isinstance(item, tuple) else item for item in value]
    return value


def _hook(module, params, settings=False):
    kept = {}
    for name in HANDLES:
        if params.get(name) is not None:
            kept[name] = params.pop(name)
    for key in ('hand_written', 'bench', 'shingles'):
        if key in params:
            params[key] = _plain(params[key])
    if isinstance(params.get('root'), os.PathLike):
        params['root'] = os.fspath(params['root'])
    for key in list(params):
        params[key] = transport.encode(params[key])
    params['_ctx'] = context(module, settings=settings)
    if 'is_idle' in kept:  # drain
        event = bridge.cancel_event()
        params['_cancelled'] = event.is_set if event is not None else (lambda: False)
        for name in ('is_idle', 'is_resident'):
            if name in kept:
                params[name] = kept[name]
        if 'is_resident' not in kept:
            params['_resident'] = module.resident
        if 'lease' in kept:
            params['lease'] = _Lease(kept['lease'])
        if 'generate' in kept:
            params['generate'] = _cancellable(kept['generate'])
        else:
            from developer_tools import chat_turn
            params['_chat_turn'] = _cancellable(chat_turn)
    texts = module.bench_texts
    if not (inspect.isfunction(texts) and hasattr(texts, '__wrapped_python__')):
        params['_bench_texts'] = texts  # a test replaced it: Rust calls it where Python would


def _result(value):
    if isinstance(value, dict) and transport.RAISE in value:
        kind = value[transport.RAISE]
        if kind == 'CancelledError':
            raise asyncio.CancelledError()
        if kind not in transport._ERRORS and kind not in ('JSONDecodeError', 'UnicodeDecodeError'):
            error = getattr(builtins, kind, None)
            if isinstance(error, type) and issubclass(error, Exception):
                raise error(value['msg'])
            raise type(kind, (Exception,), {})(value['msg'])
    return transport.result(value)


def _path(value):
    return Path(_result(value))


def _paths(value):
    return {name: Path(path) for name, path in _result(value).items()}


def _set(value):
    return {tuple(item) if isinstance(item, list) else item for item in _result(value)}


FUNCTIONS = ['base', 'enabled', 'skill_text', 'promoted', 'verified', 'skills_read', 'digest', 'writer_messages',
             '_words', '_shingles', 'bench_texts', '_hashed', 'bench_shingles', 'validate', 'after_job', 'drain',
             'usage_file', 'record_usage', 'usage_report', 'promote', 'curate']

SPEC = {
    'functions': FUNCTIONS,
    'state': [],
    'handles': True,
    'returns_on_cancel': ['drain'],
    # developer_settings.path() creates the support folder: read only where Python reads it (enabled()).
    'hooks': {**{name: _hook for name in FUNCTIONS},
              **{name: (lambda module, params: _hook(module, params, settings=True)) for name in ('enabled', 'after_job')}},
    'results': {**{name: _result for name in FUNCTIONS}, 'base': _path, 'usage_file': _path, 'promoted': _paths,
                '_shingles': _set, '_hashed': _set, 'bench_shingles': _set},
    'tests': ['test_skill_learning', 'test_developer_skills'],
}
