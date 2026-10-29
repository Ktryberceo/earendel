"""Bridge spec for chat_commands (host/crates/host/src/chat_commands.rs).

Rust drives traits whose test implementations are the Python objects, behind adapters that keep
answers JSON (`handles: True`):

- the task loop (`loop`) → LoopAdapter: bytes cross as base64, `reply()` stays an opaque object
  that `send(writer, reply)` writes, `begin_turn` hands back a TurnRef;
- a turn dict → TurnRef, the very dict (task_loop and the tests see every change);
- `Workspace` (chat_commands.Workspace, i.e. developer_workspace.Workspace) → a factory whose
  WorkspaceAdapter awaits the real `run_command`;
- exceptions are classified by the `except` clauses of chat_commands: OSError → "os",
  ValueError → "value", anything else travels back as the object and is raised again.

`ChatSandbox(root)` returns a RustChatSandbox: the Python Workspace object and the in/out paths
live here, every method is a Rust call (reset, add_input, read_outputs, run). Module limits
(MAX_OUTPUTS, MAX_OUTPUT_FILE_BYTES, MAX_TOTAL_OUTPUT_BYTES) are read at call time, so a test
that patches them is honoured. Rust answers {"result": v} or {"error": {kind, message, object?}}.

`run_turn` sees task cancellation through the shim's cancel event (`_cancelled`): Rust checks it
after every await point and takes the CancelledError branch, as Python's coroutine would.
"""
import asyncio
import base64
import builtins
import os
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402


class Opaque:
    __slots__ = ('value',)

    def __init__(self, value):
        self.value = value


def flags(error):
    if isinstance(error, OSError):
        return {'os': str(error)}
    if isinstance(error, ValueError):
        return {'value': str(error)}
    if isinstance(error, asyncio.CancelledError):
        return {'cancelled': True}
    return {'raised': Opaque(error)}


def guard(function, *args, **kwargs):
    try:
        return {'ok': function(*args, **kwargs)}
    except Exception as error:  # noqa: BLE001 - classified for Rust
        return {'error': flags(error)}


async def guard_async(awaitable):
    try:
        return {'ok': await awaitable}
    except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001
        return {'error': flags(error)}


def _module():
    return sys.modules['chat_commands']


class TurnRef:
    """The task loop's turn dict, by reference."""

    def __init__(self, turn):
        self.turn = turn

    def get(self, key):
        return self.turn.get(key)

    def item(self, key):
        return self.turn[key]

    def update(self, fields):
        self.turn.update(fields)

    def cancel_event(self):
        return self.turn['cancel_event']

    def trace(self):
        trace = self.turn.get('diagnostics')
        return trace if trace else None

    async def set_cancel_event(self):
        if self.turn.get('cancel_event'):
            self.turn['cancel_event'].set()

    async def cancel_task(self):
        task = self.turn.get('task')
        if task and not task.done():
            task.cancel()


def turn_ref(turn):
    return turn if isinstance(turn, TurnRef) else TurnRef(turn)


class LoopAdapter:
    def __init__(self, loop):
        self.loop = loop

    def auth_from(self, headers):
        return guard(self.loop.auth_from, headers)

    def reply(self, status, body):
        return guard(lambda: Opaque(self.loop.reply(status, body)))

    async def send(self, writer, reply):
        async def write():
            writer.write(reply.value)
            await writer.drain()
        return await guard_async(write())

    async def exchange(self, method, path, headers, body, timeout):
        payload = None if body is None else base64.b64decode(body)
        kwargs = {} if timeout is None else {'timeout': timeout}
        answer = await guard_async(self.loop.exchange(method, path, headers, payload, **kwargs))
        if 'ok' not in answer:
            return answer
        status, _, value = answer['ok']
        if isinstance(value, (bytes, bytearray)):
            kind = {'bytes': base64.b64encode(bytes(value)).decode()}
        elif isinstance(value, str):
            kind = {'str': value}
        else:
            kind = {'other': True}
        return {'ok': {'status': status, **kind}}

    def begin_turn(self, message_id, chat_id, headers):
        def begin():
            owned, turn = self.loop.begin_turn(message_id, chat_id, headers)
            return [bool(owned), None if turn is None else TurnRef(turn)]
        return guard(begin)

    def active_pop(self, message_id):
        return guard(lambda: (self.loop.ACTIVE.pop(message_id, None), None)[1])

    async def declare_message(self, chat_id, message_id, auth, text, files):
        answer = await guard_async(self.loop.declare_message(chat_id, message_id, auth, text, files=files, file_event=True))
        return {'ok': bool(answer['ok'])} if 'ok' in answer else answer

    def remember(self, ref):
        return guard(self.loop.remember, ref.turn)

    def start_turn(self, ref, fields, task_id, trace):
        def start():
            update = {}
            for key, value in fields.items():
                update[key] = value
                if key == 'pending_forward':
                    update.update(provider_tasks={task_id}, cancel_event=asyncio.Event(), diagnostics=trace)
            ref.turn.update(update)
        return guard(start)

    async def spawn_turn(self, ref, message_id, body, command, owner):
        turn, loop = ref.turn, self.loop

        def spawn():
            task = asyncio.create_task(_module().run_turn(loop, turn, body, command, Path(owner)))
            turn['task'] = task

            def finished(done):
                if loop.ACTIVE.get(message_id) is turn:
                    loop.ACTIVE.pop(message_id, None)
            task.add_done_callback(finished)
        return guard(spawn)


def loop_adapter(loop):
    return loop if isinstance(loop, LoopAdapter) else LoopAdapter(loop)


class WorkspaceAdapter:
    def __init__(self, workspace):
        self.workspace = workspace

    def root(self):
        return guard(lambda: os.fspath(self.workspace.root))

    async def run_command(self, argv, cancel_event, timeout, cwd, file_limit):
        return await guard_async(self.workspace.run_command(argv, cancel_event=cancel_event, timeout=timeout, cwd=cwd,
                                                            file_limit=file_limit))


def workspace_factory():
    module = _module()

    def make(root):
        return guard(lambda: WorkspaceAdapter(module.Workspace(root)))
    return make


def limits():
    module = _module()
    return {name: getattr(module, name) for name in ('MAX_OUTPUTS', 'MAX_OUTPUT_FILE_BYTES', 'MAX_TOTAL_OUTPUT_BYTES')}


def raise_from(spec):
    if spec.get('object') is not None:
        error = spec['object']
        raise error.value if isinstance(error, Opaque) else RuntimeError(error)
    kind, message = spec['kind'], spec.get('message', '')
    if kind == 'CancelledError':
        raise asyncio.CancelledError()
    if kind == 'KeyError':
        raise KeyError(message[1:-1] if message[:1] in '\'"' else message)
    cls = getattr(builtins, kind, None)
    raise (cls if isinstance(cls, type) and issubclass(cls, BaseException) else RuntimeError)(message)


def unwrap(value):
    if 'error' in value:
        raise_from(value['error'])
    return value['result']


def _count(name):
    calls = getattr(sys.modules.get('__main__'), 'CALLS', None)
    if calls is not None:
        calls[f'chat_commands.{name}'] += 1


def _call(name, params):
    _count(name)
    return unwrap(bridge.shared().call(f'chat_commands.{name}', params))


async def _call_async(name, params):
    """A Rust call from a worker thread, with the caller's loop and cancellation (as shim.py)."""
    loop = asyncio.get_running_loop()
    cancel = threading.Event()

    def in_thread():
        bridge.use_loop(loop)
        bridge.use_cancel(cancel)
        return _call(name, params)

    work = asyncio.ensure_future(asyncio.to_thread(in_thread))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        cancel.set()
        await asyncio.wait({work}, timeout=10)
        raise


def _outputs(found):
    return [(name, base64.b64decode(data)) for name, data in found]


class RustChatSandbox:
    """chat_commands.ChatSandbox with every method in Rust."""

    def __init__(self, adapter, inputs, outputs):
        self._adapter = adapter
        self.workspace = adapter.workspace
        self.inputs, self.outputs = Path(inputs), Path(outputs)

    def _params(self, **extra):
        return {'workspace': self._adapter, 'inputs': str(self.inputs), 'outputs': str(self.outputs), **extra}

    def reset(self):
        return _call('ChatSandbox.reset', self._params())

    def add_input(self, sandbox_name, data):
        return _call('ChatSandbox.add_input', self._params(sandbox_name=sandbox_name,
                                                            data=base64.b64encode(bytes(data)).decode()))

    def read_outputs(self):
        return _outputs(_call('ChatSandbox.read_outputs', self._params(_limits=limits())))

    async def run(self, command, cancel_event=None, timeout=None):
        timeout = _module().COMMAND_TIMEOUT_S if timeout is None else timeout
        result, found = await _call_async('ChatSandbox.run', self._params(command=command, cancel_event=cancel_event,
                                                                          timeout=timeout, _limits=limits()))
        return result, _outputs(found)


def _sandbox_hook(module, params):
    params['root'] = os.fspath(params['root'])
    params['_workspace'] = workspace_factory()


def _sandbox_result(value):
    found = unwrap(value)
    return RustChatSandbox(found['workspace'], found['inputs'], found['outputs'])


def _wrap(module, params):
    if 'loop' in params:
        params['loop'] = loop_adapter(params['loop'])
    if 'turn' in params:
        params['turn'] = turn_ref(params['turn'])


def _upload_hook(module, params):
    _wrap(module, params)
    params['payload'] = base64.b64encode(bytes(params['payload'])).decode()
    params['_boundary'] = None


def _run_turn_hook(module, params):
    _wrap(module, params)
    params['owner'] = os.fspath(params['owner'])
    params['_workspace'] = workspace_factory()
    params['_limits'] = limits()
    event = bridge.cancel_event()
    params['_cancelled'] = event.is_set if event is not None else None


def _safe_name_hook(module, params):
    params['taken'] = [str(t) for t in params['taken']]


def _bytes_result(value):
    return base64.b64decode(unwrap(value))


def _path_result(value):
    return Path(unwrap(value))


_PLAIN = ['safe_name', 'attachments', 'attachment_note', '_size', 'describe', 'progress', 'dispatch', 'stop']

SPEC = {
    'functions': ['sandboxes_root', 'safe_name', 'attachments', 'attachment_note', 'ChatSandbox', '_size', 'describe',
                  'upload', 'fetch_input', 'progress', 'run_turn', 'dispatch', 'stop'],
    'handles': True,
    'hooks': {'ChatSandbox': _sandbox_hook, 'safe_name': _safe_name_hook, 'upload': _upload_hook,
              'fetch_input': _wrap, 'progress': _wrap, 'run_turn': _run_turn_hook, 'dispatch': _wrap, 'stop': _wrap},
    'results': {**{name: unwrap for name in _PLAIN}, 'run_turn': unwrap, 'upload': unwrap,
                'sandboxes_root': _path_result, 'ChatSandbox': _sandbox_result, 'fetch_input': _bytes_result},
    'tests': ['test_chat_commands', 'test_chat_agent', 'test_developer_runtime'],
}
