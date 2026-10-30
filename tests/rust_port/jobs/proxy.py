"""Python proxy classes for the Rust developer job (host/crates/job/src/jobs_bridge.rs).

    install()   # developer_jobs.DeveloperJob, developer_tools.ToolLoopJob and
                # developer_review_v2.ReviewV2Mixin become proxies of the Rust job

A proxy instance binds the original constructor's signature. Values (contract, model, receipts,
bindings) go to Rust; the job's Python collaborators (workspace, generator, reviewer, chat,
notifier, observers, its asyncio.Event) stay here and travel as handles with every call, with
the module constants the Python code reads at call time and the class attributes (a subclass or
an instance may change them). Every method of the original class becomes a proxy with the
original's signature; coroutine methods run the Rust call in a worker thread with the caller's
loop and cancellation. Attributes are read from and written to Rust, except the collaborators.
Methods replaced on the instance or the class (patch.object(job, 'check')) are passed to Rust,
which calls them where the Python job would; so are the developer_jobs module functions the
context is built from (`actor_instruction`, `compact_actor_prerequisites`,
`compact_migration_feedback`) when a test replaced them with a mock. Anything Rust does not know raises AttributeError,
so a test that reaches for an unported internal fails visibly instead of passing on Python code.
"""
import asyncio
import inspect
from pathlib import Path
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bridge  # noqa: E402
import adapter as ad  # noqa: E402

OBJECT_ATTRS = ('workspace', 'generator', 'reviewer', 'chat', 'notify', 'briefer', 'progress_observer',
                'live_sink', 'cancel')
CLASS_ATTRS = ('brief_first', 'shell', 'acceptance_first', 'contract_first', 'delegate', 'INPUT_DIR', 'CHECK_DIR', 'MAX_INPUT_FILES',
               'MAX_INPUT_BYTES', 'INPUT_PREVIEW_LINES', 'INPUT_PREVIEW_CHARS', 'REFUSALS_PER_SOURCE',
               'review_v2_thinking', 'review_v2_model')
CLASS_CALLABLES = ('acceptance_generate', 'contract_generate', 'judge_generate', 'vision', 'review_v2_generate')
LATE = ('generator', 'reviewer', 'chat', 'notify', 'briefer', 'progress_observer', 'live_sink',
        'acceptance_generate', 'contract_generate', 'judge_generate', 'vision', 'review_v2_generate')
OVERRIDABLE = ('check', 'wait_for_engine', 'context', 'mandatory_checks')
MODULE_OVERRIDABLE = ('actor_instruction', 'compact_actor_prerequisites', 'compact_migration_feedback')
ORIGINALS = {}
CALLS = {}


def _count(name):
    CALLS[name] = CALLS.get(name, 0) + 1


def state():
    import developer_jobs as jobs
    import developer_tools as tools
    import developer_workspace as w
    tool_names = ('MAX_CALLS_PER_TURN', 'ACTOR_THINK', 'ACTOR_OUTPUT_TOKENS', 'ACTOR_NUM_CTX', 'MODEL_NUM_CTX', 'REVIEW_BLOCKS_PER_JOB',
                  'ACCEPTANCE_BLOCKS_PER_JOB',
                  'ACTOR_THINK_BUDGET_BYTES', 'ACTOR_TURN_LIMIT_S', 'ACTOR_TURN_FLOOR_S', 'TOOL_CONTEXT_BYTES',
                  'ELIDE_TARGET', 'KEEP_RECENT_EXCHANGES', 'READ_LIMIT_BYTES', 'OUTPUT_EXCERPT_BYTES',
                  'NO_TOOL_STREAK_LIMIT', 'PREVIOUS_OUTPUT_CHARS', 'CHANGE_LINES', 'CHANGE_WORDS', 'MAX_PLAN_BYTES')
    return {
        'jobs': {name: getattr(jobs, name) for name in ('MAX_ROUNDS', 'MAX_PLAN_BYTES', 'CONTEXT_BYTES', 'GENERATION_LIMIT_S')},
        'tools': {name: getattr(tools, name) for name in tool_names},
        'workspace': {'max_files': w.MAX_FILES, 'max_file_bytes': w.MAX_FILE_BYTES, 'max_source_bytes': w.MAX_SOURCE_BYTES,
                      'internal': sorted(w._INTERNAL), 'secret_names': sorted(w._SECRET_NAMES),
                      'secret_suffixes': sorted(w._SECRET_SUFFIXES)},
        'intent': {'DEVELOPER_LIMIT_S': jobs.DEVELOPER_LIMIT_S},
        'review': {'RECONSIDERATION_BYTES': jobs.RECONSIDERATION_BYTES},
        'scripts_dir': str(Path(jobs.__file__).resolve().parent),
    }


async def _engine_probe(limit):
    """The Python job's own wait_for_engine (I/O against the local engine, as the unchanged test
    does): the bridge keeps it in Python."""
    return await ORIGINALS['DeveloperJob'].wait_for_engine(None, limit)


SYNCED = ('feedback', 'history', 'inputs')


class SyncedList(list):
    """job.feedback / job.history as Python returns them: the job's own list. Mutating it
    (append, extend, ...) writes the list back to the Rust job."""

    def __init__(self, items, job, name):
        super().__init__(items)
        self._job, self._name = job, name

    def _sync(self):
        setattr(self._job, self._name, list(self))

    def __copy__(self):
        return list(self)

    def __deepcopy__(self, memo):
        import copy
        return copy.deepcopy(list(self), memo)

    def __reduce_ex__(self, protocol):
        return (list, (list(self),))


def _synced(method):
    def wrapper(self, *args, **kwargs):
        result = getattr(type(self).__mro__[1], method)(self, *args, **kwargs)
        self._sync()
        return self if method in ('__iadd__', '__imul__') else result
    wrapper.__name__ = method
    return wrapper


for _name in ('append', 'extend', 'insert', 'pop', 'remove', 'clear', 'sort', 'reverse', '__setitem__',
              '__delitem__', '__iadd__', '__imul__'):
    setattr(SyncedList, _name, _synced(_name))


SYNCED_DICTS = ('review_report', 'contract', 'migration_binding', 'support')


class SyncedDict(dict):
    """job.review_report (and other dict attributes) as Python returns them: the job's own dict.
    Setting or deleting a key writes the dict back to the Rust job, keeping its identity."""

    def __init__(self, items, job, name):
        super().__init__(items)
        self._job, self._name = job, name

    def _sync(self):
        setattr(self._job, self._name + '!inplace', dict(self))

    def __copy__(self):
        return dict(self)

    def __deepcopy__(self, memo):
        import copy
        return copy.deepcopy(dict(self), memo)

    def __reduce_ex__(self, protocol):
        return (dict, (dict(self),))


for _name in ('__setitem__', '__delitem__', 'update', 'pop', 'popitem', 'clear', 'setdefault'):
    setattr(SyncedDict, _name, _synced(_name))


SYNCED_SETS = ('_review_reconsidered', '_review_reconsideration_completed')


class SyncedSet(set):
    """job._review_reconsidered (and its sibling) as Python returns them: the job's own set.
    Adding or removing writes the set back to the Rust job."""

    def __init__(self, items, job, name):
        super().__init__(items)
        self._job, self._name = job, name

    def _sync(self):
        setattr(self._job, self._name, set(self))

    def __copy__(self):
        return set(self)

    def __deepcopy__(self, memo):
        return set(self)

    def __reduce_ex__(self, protocol):
        return (set, (set(self),))


for _name in ('add', 'discard', 'remove', 'pop', 'clear', 'update', 'difference_update',
              'intersection_update', 'symmetric_difference_update', '__ior__', '__iand__', '__isub__', '__ixor__'):
    setattr(SyncedSet, _name, _synced(_name))


class JobProxy:
    _tool_loop = False
    __rust_job__ = True

    def _objects(self, extra=None):
        import developer_acceptance as acc
        import developer_review_v2 as v2
        import developer_tools as tools
        import developer_workspace as w
        py = self.__dict__['_py']
        codec = self.__dict__['_codec']
        objects = {name: py.get(name) for name in OBJECT_ATTRS}
        for name in CLASS_CALLABLES:
            objects[name] = self.__dict__[name] if name in self.__dict__ else getattr(type(self), name, None)
        # The job's collaborators are read when Rust uses them (a generator may replace the
        # reviewer mid-run, as tests do): Rust gets a late reference, resolved by the adapter.
        for name in LATE:
            if objects.get(name) is not None:
                objects[name] = '@' + name
        overrides = {}
        for name in OVERRIDABLE:
            if name in self.__dict__:
                overrides[name] = self.__dict__[name]
            else:
                current = getattr(type(self), name, None)
                if current is not None and not getattr(current, '__rust_proxy__', False):
                    overrides[name] = getattr(self, name)
        # Module functions a test replaced with a mock (`patch('developer_jobs.actor_instruction')`):
        # Rust calls the replacement where Python calls the function. Only mocks: the shim's own
        # proxies of these functions are Rust already.
        import developer_jobs as jobs
        from unittest import mock
        for name in MODULE_OVERRIDABLE:
            current = getattr(jobs, name, None)
            if isinstance(current, mock.NonCallableMock):
                overrides[name] = current
        objects['overrides'] = overrides
        objects['adapter'] = self.__dict__['_adapter']
        objects['engine_probe'] = _engine_probe
        objects['thinking_supported'] = tools.thinking_supported
        objects['chat_turn_module'] = tools.chat_turn
        objects['chat_turn_default'] = ORIGINALS['ollama_chat_default']
        objects['schemas'] = {name: codec.ref(getattr(v2, name)) for name in
                              ('EXTRACT_SCHEMA', 'TRACE_SCHEMA', 'MISMATCH_SCHEMA', 'JUDGE_SCHEMA')}
        objects['schemas']['SPEC_SCHEMA'] = codec.ref(acc.SPEC_SCHEMA)
        objects['validator_for'] = v2.validator_for
        objects['workspace_class'] = w.Workspace
        if extra:
            objects.update(extra)
        return {k: v for k, v in objects.items() if v is not None}

    def _class(self):
        values = {'tool_loop': self._tool_loop, 'review_v2': isinstance(self, ORIGINALS['marker'])}
        for name in CLASS_ATTRS:
            if name in self.__dict__:
                values[name] = self.__dict__['_codec'].encode(self.__dict__[name])
            elif any(name in vars(c) for c in type(self).__mro__):
                values[name] = self.__dict__['_codec'].encode(getattr(type(self), name))
        return values

    def _params(self, args, extra=None):
        codec = self.__dict__['_codec']
        return {'args': {k: codec.encode(v) for k, v in args.items()}, '__objects__': self._objects(extra),
                '__state__': state(), '__class__': self._class()}

    def _call_sync(self, method, args, extra=None):
        _count(method)
        reply = bridge.shared().call('obj.call', {'id': self.__dict__['_rust_id'], 'method': method,
                                                   'params': self._params(args, extra)})
        return ad.result(self.__dict__['_codec'], reply)

    async def _call_async(self, method, args, extra=None):
        _count(method)
        loop = asyncio.get_running_loop()
        cancel = threading.Event()
        params = self._params(args, extra)
        params['__cancel__'] = cancel
        rust_id = self.__dict__['_rust_id']

        def in_thread():
            bridge.use_loop(loop)
            bridge.use_cancel(cancel)
            return bridge.shared().call('obj.call', {'id': rust_id, 'method': method, 'params': params})

        work = asyncio.ensure_future(asyncio.to_thread(in_thread))
        try:
            reply = await asyncio.shield(work)
        except asyncio.CancelledError:
            cancel.set()
            await asyncio.wait({work}, timeout=30)
            raise
        return ad.result(self.__dict__['_codec'], reply)

    def _late(self, name):
        if name in CLASS_CALLABLES:
            return self.__dict__[name] if name in self.__dict__ else getattr(type(self), name, None)
        return self.__dict__['_py'].get(name)

    def _stream(self, value):
        self._call_sync('stream_progress', {'value': value})

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        py = self.__dict__.get('_py')
        if py is None:
            raise AttributeError(name)
        if name in OBJECT_ATTRS:
            return py.get(name)
        if name in CLASS_CALLABLES:
            return getattr(type(self), name, None)
        reply = bridge.shared().call('obj.call', {'id': self.__dict__['_rust_id'], 'method': '__getattr__',
                                                   'params': {'name': name}})
        try:
            value = ad.result(self.__dict__['_codec'], reply)
            if name in SYNCED and isinstance(value, list):
                return SyncedList(value, self, name)
            if name in SYNCED_DICTS and isinstance(value, dict):
                return SyncedDict(value, self, name)
            if name in SYNCED_SETS and isinstance(value, set):
                return SyncedSet(value, self, name)
            return value
        except AttributeError:
            raise AttributeError(f'{type(self).__name__} (Rust) has no ported attribute {name!r}') from None

    def __setattr__(self, name, value):
        if name == 'preferences_path' and value is not None:
            import os
            value = os.fspath(value)
        if name in OBJECT_ATTRS:
            self.__dict__['_py'][name] = value
        elif name in CLASS_ATTRS or name in CLASS_CALLABLES or name in OVERRIDABLE or callable(getattr(type(self), name, None)):
            if name not in CLASS_ATTRS and name not in CLASS_CALLABLES and name not in OVERRIDABLE:
                raise AttributeError(f'{type(self).__name__} (Rust): replacing method {name!r} is not ported')
            self.__dict__[name] = value
        else:
            if name == '_review_attempt' and isinstance(value, dict):
                # Identity does not cross the bridge: say whether the report is the job's own
                # review_report dict and the reviewer the job's own reviewer (Python's `is`).
                report, reviewer = value.get('report'), value.get('reviewer')
                value = {key: item for key, item in value.items() if key != 'reviewer'}
                value['report_is_current'] = (isinstance(report, SyncedDict) and report._job is self
                                              and report._name == 'review_report')
                value['reviewer_is_current'] = reviewer is self.__dict__['_py'].get('reviewer')
                # With the collaborators, so Rust records the identity of the job's reviewer.
                params = {**self._params({}), 'name': name, 'value': self.__dict__['_codec'].encode(value)}
            else:
                params = {'name': name, 'value': self.__dict__['_codec'].encode(value)}
            reply = bridge.shared().call('obj.call', {'id': self.__dict__['_rust_id'], 'method': '__setattr__',
                                                       'params': params})
            ad.result(self.__dict__['_codec'], reply)

    def __delattr__(self, name):
        if name in self.__dict__:
            del self.__dict__[name]
        else:
            raise AttributeError(name)

    def __del__(self):
        if '_rust_id' in self.__dict__:
            bridge.drop_later(('obj.drop', {'id': self.__dict__['_rust_id']}))


def _method(original, name):
    function = inspect.getattr_static(original, name)
    static = isinstance(function, staticmethod)
    target = function.__func__ if isinstance(function, (staticmethod, classmethod)) else function
    signature = inspect.signature(target)
    is_async = inspect.iscoroutinefunction(target)

    def bind(args, kwargs, with_self):
        bound = signature.bind(*args, **kwargs) if not with_self else signature.bind(None, *args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        if with_self:
            params.pop(next(iter(signature.parameters)), None)
        for p in signature.parameters.values():
            if p.kind is inspect.Parameter.VAR_KEYWORD and p.name in params:
                params[p.name] = dict(params[p.name])
        return params

    def split(params):
        extra = {}
        if name == 'generation':
            extra['arg_generator'] = params.pop('generator')
        return params, extra

    if static:
        def proxy(*args, **kwargs):
            module = ORIGINALS['module_job']
            params = bind(args, kwargs, False)
            return module._call_sync(name, params)
        proxy = staticmethod(proxy)
    elif is_async:
        async def proxy(self, *args, **kwargs):
            params, extra = split(bind(args, kwargs, True))
            return await self._call_async(name, params, extra)
    else:
        def proxy(self, *args, **kwargs):
            params, extra = split(bind(args, kwargs, True))
            return self._call_sync(name, params, extra)
    target_proxy = proxy.__func__ if static else proxy
    target_proxy.__name__ = name
    target_proxy.__rust_proxy__ = True
    target_proxy.__signature__ = signature
    return proxy


def _make(original, base, tool_loop, own_only):
    namespace = {'__module__': original.__module__, '__qualname__': original.__qualname__, '_tool_loop': tool_loop,
                 '__doc__': original.__doc__}
    classes = [original] if own_only else [c for c in original.__mro__ if c is not object]
    seen = set()
    for cls in classes:
        for name, value in vars(cls).items():
            if name in seen or (name.startswith('__') and name != '__init__'):
                continue
            seen.add(name)
            if name == '__init__':
                continue
            raw = inspect.getattr_static(original, name)
            if inspect.isfunction(raw) or isinstance(raw, (staticmethod, classmethod)) and callable(raw.__func__):
                if name in CLASS_CALLABLES:
                    namespace[name] = raw
                    continue
                namespace[name] = _method(original, name)
            elif not isinstance(raw, property):
                namespace[name] = raw
    init_signature = inspect.signature(original.__init__)

    def __init__(self, *args, **kwargs):
        bound = init_signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        params.pop(next(iter(init_signature.parameters)), None)
        codec = ad.Codec()
        object.__setattr__(self, '_codec', codec)
        py = {'cancel': asyncio.Event(), 'progress_observer': None, 'live_sink': None}
        for name in ('workspace', 'generator', 'reviewer', 'chat', 'notify', 'briefer'):
            if name in params:
                py[name] = params.pop(name)
        if tool_loop:
            import developer_jobs
            py['generator'] = developer_jobs.generate_plan.__wrapped_python__ \
                if hasattr(developer_jobs.generate_plan, '__wrapped_python__') else ORIGINALS['generate_plan']
        object.__setattr__(self, '_py', py)
        object.__setattr__(self, '_adapter', ad.Adapter(codec, stream=self._stream, live=lambda: py.get('live_sink'),
                                                        late=self._late))
        values = {k: codec.encode(v) for k, v in params.items()}
        handle = bridge.shared().call('obj.new', {'class': 'developer_jobs.Job', 'params': {
            'args': values, '__state__': state(), '__class__': self._class()}})
        object.__setattr__(self, '_rust_id', handle['__rust_object__'])
        self._call_sync('__init__', params)

    __init__.__signature__ = init_signature
    namespace['__init__'] = __init__
    return type(original.__name__, (base,), namespace)


class ModuleJob:
    """A Rust job used only for the static methods (elided_call)."""
    _call_sync = None


def install():
    """Replace the job classes with proxies (idempotent). Returns {original id: proxy}."""
    import developer_jobs
    import developer_review_v2
    import developer_tools
    if 'DeveloperJob' in ORIGINALS:
        return ORIGINALS['replaced']
    ORIGINALS['DeveloperJob'] = developer_jobs.DeveloperJob
    ORIGINALS['ToolLoopJob'] = developer_tools.ToolLoopJob
    ORIGINALS['ReviewV2Mixin'] = developer_review_v2.ReviewV2Mixin
    ORIGINALS['generate_plan'] = inspect.signature(developer_jobs.DeveloperJob.__init__).parameters['generator'].default
    ORIGINALS['ollama_chat_default'] = inspect.signature(developer_review_v2.ollama_generate).parameters['chat'].default

    class ReviewV2Mixin:
        """Marker: a job class with the v2 reviewer (developer_review_v2.ReviewV2Mixin in Rust)."""
        REFUSALS_PER_SOURCE = ORIGINALS['ReviewV2Mixin'].REFUSALS_PER_SOURCE
        review_v2_thinking = ORIGINALS['ReviewV2Mixin'].review_v2_thinking
        review_v2_generate = None
        review_v2_model = None
    ReviewV2Mixin.__module__ = 'developer_review_v2'
    ORIGINALS['marker'] = ReviewV2Mixin

    rust_job = _make(ORIGINALS['DeveloperJob'], JobProxy, False, own_only=False)
    rust_tool = _make(ORIGINALS['ToolLoopJob'], rust_job, True, own_only=True)
    # Methods the mixin overrides keep the base signatures (same names); nothing to add.

    class _Static:
        def _call_sync(self, name, params):
            _count(name)
            reply = bridge.shared().call('obj.call', {'id': self.rust_id, 'method': name, 'params': {'args': params}})
            return ad.result(ad.Codec(), reply)
    static = _Static()
    static.rust_id = bridge.shared().call('obj.new', {'class': 'developer_jobs.Job', 'params': {
        'args': {'contract': {}, 'model': None, 'prepared_support': None}, '__state__': None,
        '__class__': {'tool_loop': True}}})['__rust_object__']
    ORIGINALS['module_job'] = static

    replaced_functions = _install_functions(static)
    developer_jobs.DeveloperJob = rust_job
    developer_tools.ToolLoopJob = rust_tool
    developer_review_v2.ReviewV2Mixin = ReviewV2Mixin
    replaced = {id(ORIGINALS['DeveloperJob']): rust_job, id(ORIGINALS['ToolLoopJob']): rust_tool,
                id(ORIGINALS['ReviewV2Mixin']): ReviewV2Mixin}
    replaced.update(replaced_functions)
    ORIGINALS['replaced'] = replaced
    rebind(replaced)
    return replaced


JOB_FUNCTIONS = ('validate_plan', 'apply_plan_changes', 'rust_error_summary', 'plan_schema_for_messages',
                 'compact_actor_prerequisites', 'compact_migration_feedback', 'non_rust_context_prerequisites',
                 'actor_instruction', 'test_evidence', 'guard_test_result')
TOOL_FUNCTIONS = ('turn_limit_for', '_excerpt', '_failure_focus', '_host_problem', '_frame_timeline', '_code',
                  '_step_text', '_step_row', '_duration', '_example', 'example_from', '_closest_fragment', '_size', '_shown')


def _function_proxy(static, module, name):
    original = getattr(module, name)
    signature = inspect.signature(original)

    def proxy(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        codec = ad.Codec()
        objects = None
        if name == 'apply_plan_changes':
            objects = {'adapter': ad.Adapter(codec), 'workspace': params.pop('workspace')}
        if name == 'rust_error_summary' and params.get('workspace_root') is not None:
            params['workspace_root'] = str(params['workspace_root'])
        _count('fn.' + name)
        body = {'args': {k: codec.encode(v) for k, v in params.items()}, '__state__': state()}
        if objects is not None:
            body['__objects__'] = objects
        reply = bridge.shared().call('obj.call', {'id': static.rust_id, 'method': 'fn.' + name, 'params': body})
        value = ad.result(codec, reply)
        if name == 'validate_plan':
            return bound.arguments['value']
        if name == 'actor_instruction':
            import developer_jobs
            return next((text for text in (developer_jobs.NON_RUST_INSTRUCTION, developer_jobs.INSTRUCTION)
                         if text == value), value)
        if name == 'plan_schema_for_messages':
            import developer_jobs
            return developer_jobs.PLAN_SCHEMA if value['identity'] else value['schema']
        return value

    proxy.__name__ = name
    proxy.__wrapped_python__ = original
    proxy.__signature__ = signature
    return proxy


def _install_functions(static):
    import developer_jobs
    import developer_tools
    replaced = {}
    for module, names in ((developer_jobs, JOB_FUNCTIONS), (developer_tools, TOOL_FUNCTIONS)):
        for name in names:
            original = getattr(module, name)
            proxy = _function_proxy(static, module, name)
            setattr(module, name, proxy)
            replaced[id(original)] = proxy
    return replaced


def rebind(replaced):
    """Modules that did `from developer_jobs import DeveloperJob` hold the original class."""
    for module in list(sys.modules.values()):
        namespace = getattr(module, '__dict__', None)
        if not namespace or getattr(module, '__name__', '').startswith(('unittest', 'json', 'importlib', 'rust_port')):
            continue
        for key, value in list(namespace.items()):
            proxy = replaced.get(id(value))
            if proxy is not None and namespace[key] is not proxy:
                namespace[key] = proxy
