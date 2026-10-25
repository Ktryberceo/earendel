"""Python proxy classes for Rust objects that live in the bridge (earendel_core::objects).

    Job = rust_class('developer_tools.ToolLoopJob', original=developer_tools.ToolLoopJob,
                     methods={'run': 'async', 'progress_snapshot': 'sync'},
                     attributes=('history', 'turns'))

An instance binds the original class's constructor signature, sends the bound arguments (Python
objects travel as handles Rust can call back) and keeps the object id. Listed methods become
proxies with the original's signature, coroutine methods are run in a worker thread with the
caller's loop and cancellation (as shim.py does for functions); listed attributes are read from
Rust on access. Anything else raises AttributeError, so a test that reaches for an unported
internal fails visibly instead of passing on Python code.
"""
import asyncio
import inspect
import threading

import bridge


def _call(object_id, method, params):
    return bridge.shared().call('obj.call', {'id': object_id, 'method': method, 'params': params})


def _method(original_class, name, kind):
    original = getattr(original_class, name, None)
    signature = inspect.signature(original) if original is not None else None

    def bind(self, args, kwargs):
        if signature is None:
            return {'args': list(args), 'kwargs': kwargs}
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        params.pop(next(iter(signature.parameters)), None)  # self
        return params

    if kind == 'async':
        async def proxy(self, *args, **kwargs):
            params = bind(self, args, kwargs)
            loop = asyncio.get_running_loop()
            cancel = threading.Event()

            def in_thread():
                bridge.use_loop(loop)
                bridge.use_cancel(cancel)
                return _call(self._rust_id, name, {**params, '__cancel__': cancel})

            work = asyncio.ensure_future(asyncio.to_thread(in_thread))
            try:
                return self._convert(name, await asyncio.shield(work))
            except asyncio.CancelledError:
                cancel.set()
                await asyncio.wait({work}, timeout=10)
                raise
    else:
        def proxy(self, *args, **kwargs):
            return self._convert(name, _call(self._rust_id, name, bind(self, args, kwargs)))
    proxy.__name__ = name
    return proxy


def rust_class(class_name, *, original, methods, attributes=(), convert=None, hook=None):
    """A proxy class for the Rust class registered as `class_name`.

    `methods`: {name: 'sync' | 'async'}. `attributes`: names read from Rust. `convert(name, value)`
    turns a JSON result back into Python objects; `hook(params)` adjusts constructor arguments.
    """
    signature = inspect.signature(original.__init__)

    def __init__(self, *args, **kwargs):
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        params.pop(next(iter(signature.parameters)), None)
        if hook:
            hook(params)
        handle = bridge.shared().call('obj.new', {'class': class_name, 'params': params})
        object.__setattr__(self, '_rust_id', handle['__rust_object__'])

    def __getattr__(self, name):
        if name in attributes:
            return self._convert(name, _call(self._rust_id, '__getattr__', {'name': name}))
        raise AttributeError(f'{class_name} (Rust) has no ported attribute {name!r}')

    def __del__(self):
        try:
            bridge.shared().call('obj.drop', {'id': self._rust_id})
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass

    def _convert(self, name, value):
        return convert(name, value) if convert else value

    namespace = {'__init__': __init__, '__getattr__': __getattr__, '__del__': __del__, '_convert': _convert,
                 '__module__': original.__module__, '__qualname__': original.__qualname__,
                 '__rust_class__': class_name}
    for name, kind in methods.items():
        namespace[name] = _method(original, name, kind)
    return type(original.__name__, (), namespace)
