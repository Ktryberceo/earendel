"""Python proxies of the Rust developer_agents classes (host/crates/job/src/developer_agents/).

    install()   # after tests/rust_port/jobs/proxy.py install(): ModelProxy and ExternalAgentJob

`ExternalAgentJob` is built like the job proxies of tests/rust_port/jobs/proxy.py (its own
methods become proxies with the original signatures, the inherited ones are the Rust tool-loop
job's), but constructs `developer_agents.ExternalAgentJob`, which owns an inner Rust job. A test
that replaced `developer_agents.agent_command` (the fake agents) has its replacement passed with
every call; otherwise Rust's own `agent_command` runs.
"""
import asyncio
import collections
import inspect
import os
from pathlib import Path
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'jobs'))
import bridge  # noqa: E402
import adapter as ad  # noqa: E402

CALLS = collections.Counter()
ORIGINALS = {}


class RustModelProxy:
    """developer_agents.ModelProxy in Rust."""

    def __init__(self, model, upstream_port=11434, thinking=False):
        handle = bridge.shared().call('obj.new', {'class': 'developer_agents.ModelProxy', 'params': {
            'args': {'model': ad.Codec().encode(model), 'upstream_port': upstream_port, 'thinking': thinking}}})
        object.__setattr__(self, '_rust_id', handle['__rust_object__'])

    def _call(self, method, **params):
        CALLS['ModelProxy.' + method] += 1
        return ad.result(ad.Codec(), bridge.shared().call('obj.call', {'id': self._rust_id, 'method': method,
                                                                      'params': params}))

    async def start(self):
        await asyncio.to_thread(self._call, 'start')
        return self

    async def close(self):
        await asyncio.to_thread(self._call, 'close')

    def __getattr__(self, name):
        if name in ('port', 'refused', 'requests', 'model', 'upstream_port', 'thinking'):
            return self._call('__getattr__', name=name)
        raise AttributeError(f'ModelProxy (Rust) has no ported attribute {name!r}')

    def __del__(self):
        if sys.is_finalizing():
            return
        try:
            bridge.shared().call('obj.call', {'id': self._rust_id, 'method': 'close', 'params': {}})
            bridge.shared().call('obj.drop', {'id': self._rust_id})
        except Exception:  # noqa: BLE001
            pass


PATHS = ('binary', 'workdir', 'agent_home', 'log_dir')


def _job_class(jobs):
    import developer_agents
    import developer_tools
    original = ORIGINALS['ExternalAgentJob']
    cls = jobs._make(original, developer_tools.ToolLoopJob, True, own_only=True)
    init_signature = inspect.signature(original.__init__)

    generated = cls.__init__  # the job proxy's own constructor, which builds 'developer_jobs.Job'

    def __init__(self, *args, **kwargs):
        bound = init_signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        params.pop(next(iter(init_signature.parameters)), None)
        for key in PATHS:
            if isinstance(params.get(key), os.PathLike):
                params[key] = os.fspath(params[key])
        params['readable'] = [os.fspath(item) for item in params['readable']]
        shared = bridge.shared()
        real = shared.call
        me = threading.get_ident()

        def call(name, params=None, state=None):
            # This class is developer_agents.ExternalAgentJob in Rust (it owns the inner job).
            if name == 'obj.new' and threading.get_ident() == me and params.get('class') == 'developer_jobs.Job':
                params = {**params, 'class': 'developer_agents.ExternalAgentJob'}
            return real(name, params, state)
        shared.call = call
        try:
            generated(self, **params)
        finally:
            del shared.call

    def _objects(self, extra=None):
        objects = jobs.JobProxy._objects(self, extra)
        command = developer_agents.agent_command
        if not hasattr(command, '__wrapped_python__'):
            objects['agent_command'] = command
        return objects

    def __getattr__(self, name):
        value = jobs.JobProxy.__getattr__(self, name)
        if name in ('workdir', 'agent_home') and isinstance(value, str):
            return Path(value)
        return value

    __init__.__signature__ = init_signature
    cls.__init__ = __init__
    cls._objects = _objects
    cls.__getattr__ = __getattr__
    return cls


def install():
    """Replace ModelProxy and ExternalAgentJob (idempotent). Returns {original id: proxy}."""
    import proxy as jobs  # tests/rust_port/jobs/proxy.py, installed first
    import developer_agents
    if 'ExternalAgentJob' not in ORIGINALS:
        ORIGINALS['ExternalAgentJob'] = developer_agents.ExternalAgentJob
        ORIGINALS['ModelProxy'] = developer_agents.ModelProxy
        RustModelProxy.__name__ = RustModelProxy.__qualname__ = 'ModelProxy'
        RustModelProxy.__module__ = 'developer_agents'
        ORIGINALS['job'] = _job_class(jobs)
        developer_agents.ExternalAgentJob = ORIGINALS['job']
        developer_agents.ModelProxy = RustModelProxy
    return {id(ORIGINALS['ExternalAgentJob']): ORIGINALS['job'], id(ORIGINALS['ModelProxy']): RustModelProxy}
