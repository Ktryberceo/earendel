"""Bridge spec for chat_agent (host/crates/host/src/chat_agent.rs).

Module state travels explicitly: `_routes` is `developer_intent._ROUTES` (the route memo),
`_routes_file` is `ROUTES_FILE`, `_ollama_url` is `OLLAMA_URL`. Rust answers
{"result": v} | {"unavailable": reason} | {"raise": {kind, message, object?}} and, for
route_request/load_routes, the memo after the call; the converters write it back into the very
dict Python holds (keeping the stored route identical to body[ROUTE_KEY], as in Python) before
returning or raising.

Python callables travel as handles (`handles: True`) behind small adapters whose answers are
JSON: a `stream(payload, timeout)` fake becomes an object with `start`/`next`, its exceptions
classified by the `except` clause that would catch them in `_first_action` (URLError, TimeoutError,
OSError → "os" with str(error); ValueError → "value"; anything else travels back as the
exception object and is raised again unchanged). `decide(messages, project)` is wrapped the same
way, with AgentUnavailable reported by its reason. The default `stream=_stream` means the Rust
HTTP transport (OllamaHttp) against `OLLAMA_URL`.
"""
import builtins
import http.client
import os
from pathlib import Path
import sys


class Opaque:
    """A Python object that only travels through Rust (an exception)."""
    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value


def flags(error):
    if isinstance(error, OSError):        # urllib.error.URLError and TimeoutError are OSErrors
        return {'os': str(error)}
    if isinstance(error, ValueError):
        return {'value': True}
    return {'raised': Opaque(error)}


class StreamAdapter:
    def __init__(self, stream):
        self.stream, self.chunks = stream, None

    def start(self, payload, timeout):
        try:
            self.chunks = iter(self.stream(payload, timeout))
        except Exception as error:  # noqa: BLE001 - classified for Rust
            return flags(error)
        return None

    def next(self):
        try:
            chunk = next(self.chunks)
        except StopIteration:
            return {'end': True}
        except Exception as error:  # noqa: BLE001
            return flags(error)
        return {'chunk': chunk if isinstance(chunk, dict) else None, 'dict': isinstance(chunk, dict)}


def raise_from(module, spec):
    if spec.get('object') is not None:
        error = spec['object']
        raise error.value if isinstance(error, Opaque) else RuntimeError(error)
    kind, message = spec['kind'], spec.get('message', '')
    if kind == 'KeyError':
        raise KeyError(message[1:-1] if message[:1] in '\'"' else message)
    if kind == 'IncompleteRead':
        raise http.client.IncompleteRead(b'')
    if hasattr(http.client, kind):
        raise getattr(http.client, kind)(message)
    cls = getattr(builtins, kind, None)
    raise (cls if isinstance(cls, type) and issubclass(cls, BaseException) else RuntimeError)(message)


def _module():
    return sys.modules['chat_agent']


def _routes():
    return sys.modules['developer_intent']._ROUTES


def unwrap(value):
    module = _module()
    if 'unavailable' in value:
        raise module.AgentUnavailable(value['unavailable'])
    if 'raise' in value:
        raise_from(module, value['raise'])
    return value['result']


def write_routes(new, route=None):
    """The memo after the call, keeping unchanged entries (and the current route) identical."""
    old = _routes()
    key = route.get('text_sha256') if isinstance(route, dict) else None
    kept = {}
    for k, v in new.items():
        if route is not None and k == key and v == route:
            kept[k] = route
        elif k in old and old[k] == v:
            kept[k] = old[k]
        else:
            kept[k] = v
    old.clear()
    old.update(kept)


def _state(module, params):
    params['_routes'] = _routes()
    params['_routes_file'] = None if module.ROUTES_FILE is None else os.fspath(module.ROUTES_FILE)
    params['_ollama_url'] = module.OLLAMA_URL


def _stream_hook(module, params):
    _state(module, params)
    stream = params['stream']
    params['stream'] = None if stream is _DEFAULT_STREAM.get('fn') else StreamAdapter(stream)


def _route_hook(module, params):
    _state(module, params)
    decide = params['decide']
    if decide is not None:
        def wrapped(messages, project):
            try:
                return {'action': decide(messages, project)}
            except module.AgentUnavailable as error:
                return {'unavailable': str(error)}
            except Exception as error:  # noqa: BLE001
                return {'raised': Opaque(error)}
        params['decide'] = wrapped


def _route_result(value, args):
    body = args['body']
    if isinstance(body, dict):
        body.pop(_module().ROUTE_KEY, None)
        if value.get('route_key') is not None:
            body[_module().ROUTE_KEY] = value['route_key']
    route = body.get(_module().ROUTE_KEY) if isinstance(body, dict) else None
    write_routes(value['routes'], route)
    result = unwrap(value)
    return route if result is not None and route is not None and result == route else result


def _load_hook(module, params):
    _state(module, params)
    params['path'] = os.fspath(params['path'])


def _load_result(value, args):
    _module().ROUTES_FILE = Path(args['path'])
    write_routes(value['routes'])
    return None


def _plain(value):
    return unwrap(value)


_DEFAULT_STREAM = {}
_FUNCTIONS = ['text_sha256', '_action_from_call', 'think_for', 'first_action', '_first_action', 'keyword_opinion',
              'conversation', 'project_note', 'chat_model', 'agent_model', 'route_request', 'load_routes',
              'save_routes', 'project_mode_requested']


def _default_stream_once(module, params):
    _DEFAULT_STREAM.setdefault('fn', module._stream)
    _stream_hook(module, params)


SPEC = {
    'functions': _FUNCTIONS,
    'handles': True,
    'hooks': {**{name: _state for name in _FUNCTIONS},
              'first_action': _default_stream_once, '_first_action': _default_stream_once,
              'route_request': _route_hook, 'load_routes': _load_hook},
    'results': {**{name: _plain for name in _FUNCTIONS},
                'route_request': _route_result, 'load_routes': _load_result},
    'tests': ['test_chat_agent', 'test_developer_intent', 'test_developer_routing', 'test_developer_runtime'],
}
