"""delegate: Arc hands one focused job to a subagent with a fresh, short context (2026-10-26, founder).

Small local models degrade as the conversation grows. A subagent starts from its own short
instruction and the task Arc wrote, works with a restricted tool set for a bounded number of
turns, and returns one short result; Arc's context grows by that result only. With one GPU the
subagent runs on the job's own model, in turn with Arc, through the job's own tool execution
(same sandbox, same guarded writer). It can never finish the job, ask the person or delegate again.

Kinds:
- explore: read files and skills, report what is where;
- diagnose: also run checks and commands (commands write only in build/), report the cause;
- experiment: also write and edit files to try an idea; every source it changed is restored
  afterwards, so Arc gets what was learned, not a changed project.
"""
import json
import time

KINDS = {
    'explore': ('list_files', 'read_file', 'read_skill'),
    'diagnose': ('list_files', 'read_file', 'read_skill', 'run_check', 'run_command'),
    'experiment': ('list_files', 'read_file', 'read_skill', 'run_check', 'run_command', 'write_file', 'apply_edit'),
}
MAX_TURNS = 10
MAX_CALLS_PER_TURN = 4
DELEGATIONS_PER_JOB = 6
TASK_CHARS = 2000
RESULT_CHARS = 2000
# The subagent's whole conversation; past it, one last turn may only report (Arc's own view is 144 KB).
CONTEXT_BYTES = 64 * 1024
OUTPUT_TOKENS = 8192
THINK_BUDGET_BYTES = 8 * 1024
# Wall clock per delegation: ten reasoning turns of the dense Medium model (~8-10 tokens/s, M1.15).
WALL_LIMIT_S = 900

ARGUMENTS = (('task',), ('kind',))
TOOL = {'type': 'function', 'function': {
    'name': 'delegate',
    'description': ('Hand one focused question to a helper that starts with a fresh, empty context and '
                    'returns a short answer (at most 2000 characters), so your own context stays small. '
                    'kind explore: it reads files and reports what is where; diagnose: it may also run checks '
                    'and commands to find the cause of a failure; experiment: it may also write files and run '
                    'them to test an idea, and everything it changed is undone afterwards. It cannot finish '
                    'the job or change the project for you. Write the task so it stands alone: the helper '
                    'knows nothing of the request or of your work.'),
    'parameters': {'type': 'object', 'properties': {
        'task': {'type': 'string', 'description': 'The question and what the answer must contain.'},
        'kind': {'type': 'string', 'enum': list(KINDS), 'description': 'explore (default), diagnose or experiment.'}},
        'required': ['task']}}}
REPORT = {'type': 'function', 'function': {
    'name': 'report',
    'description': 'Give your answer and end your work. Facts with evidence: paths, line numbers, exact output.',
    'parameters': {'type': 'object', 'properties': {'result': {'type': 'string'}}, 'required': ['result']}}}

RULES = {
    'explore': 'You only read: you cannot change files or run programs.',
    'diagnose': ('You can read, run checks and run commands; commands write only in build/. You cannot change '
                 'source files.'),
    'experiment': ('You can write and edit files and run them to test an idea. Every file you change is restored '
                   'when you report: report what you learned, not the code.'),
}
INSTRUCTION = '''<role>
You are a helper inside a local, offline project workspace. An engineer gave you one
focused task. Do only that task with your tools, then call report with a short, factual
answer.
</role>

<rules>
- Paths are relative to the workspace. There is no network.
- {rule} You cannot finish the project.
- At most {calls} tool calls per turn; you have {turns} turns.
- The answer holds evidence: file paths, line numbers or exact output lines, at most
  {chars} characters. Say plainly what you could not establish.
</rules>'''


def _size(messages):
    return len(json.dumps(messages, ensure_ascii=False).encode())


def _refusal(reason, **detail):
    return {'ok': False, 'reason': reason, **detail}


async def delegate(job, arguments, turn):
    """Run one subagent for Arc's delegate call; returns the bounded result Arc sees."""
    if not getattr(job, 'delegate', False):
        return _refusal('delegate_disabled')
    task, kind = arguments['task'].strip(), arguments.get('kind', 'explore') or 'explore'
    if kind not in KINDS:
        return _refusal('unknown_kind', kinds=list(KINDS))
    if not task:
        return _refusal('empty_task')
    if len(task) > TASK_CHARS:
        return _refusal('task_too_long', limit=TASK_CHARS)
    job._delegations = getattr(job, '_delegations', 0) + 1
    if job._delegations > DELEGATIONS_PER_JOB:
        return _refusal('delegation_limit', limit=DELEGATIONS_PER_JOB)
    job.live('step', f'Delego ({kind}): {task[:120]}')
    before = {row['path']: job.workspace.read_file(row['path']) for row in job.workspace.list_files()} \
        if kind == 'experiment' else None
    run = _Subagent(job, task, kind, turn)
    try:
        outcome = await run.work()
    finally:
        restored = _restore(job, before) if before is not None else None
    job.history.append({'step': turn, 'phase': 'delegate', 'kind': kind, 'turns': run.turns, 'ok': outcome['ok'],
                        **{key: outcome[key] for key in ('reason', 'budget_reached') if key in outcome},
                        **({'restored': restored} if restored else {})})
    return {**outcome, 'kind': kind, 'turns': run.turns, **({'restored': restored} if restored else {})}


def _restore(job, before):
    """Put back every source the experiment changed or created; returns their paths."""
    workspace = job.workspace
    now = {row['path']: row for row in workspace.list_files()}
    touched = sorted(path for path in now if path not in before or workspace.read_file(path) != before[path])
    for path in touched:
        if path in before:
            workspace.write_file(path, before[path])
            continue
        for _ in range(64):  # each write of a new file left one version; the first is "absent"
            if path not in {row['path'] for row in workspace.list_files()}:
                break
            workspace.rollback_file(path)
    missing = sorted(set(before) - set(now))
    for path in missing:
        workspace.write_file(path, before[path])
    if hasattr(job, 'current_review'):
        job.current_review()
    return touched + missing


class _Subagent:
    def __init__(self, job, task, kind, parent_turn):
        self.job, self.task, self.kind, self.parent_turn = job, task, kind, parent_turn
        self.allowed = KINDS[kind]
        self.turns = 0

    def tools(self):
        import developer_tools
        offered = developer_tools.TOOLS if self.job.shell else developer_tools.NO_SHELL_TOOLS
        return [tool for tool in offered if tool['function']['name'] in self.allowed] + [REPORT]

    def opening(self):
        system = INSTRUCTION.format(rule=RULES[self.kind], calls=MAX_CALLS_PER_TURN, turns=MAX_TURNS,
                                    chars=RESULT_CHARS)
        files = '\n'.join(f'- {row["path"]} ({row["bytes"]} bytes)' for row in self.job.workspace.list_files())
        parts = [f'<task>\n{self.task}\n</task>', '<files>\n' + (files or '(none)') + '\n</files>']
        if 'run_command' in self.allowed and hasattr(self.job.workspace, 'commands'):
            commands = self.job.workspace.commands().get('commands', {})
            parts.append('<commands>installed: ' + (', '.join(n for n, ok in commands.items() if ok) or 'none')
                         + '</commands>')
        return [{'role': 'system', 'content': system}, {'role': 'user', 'content': '\n'.join(parts)}]

    async def work(self):
        import developer_tools
        job = self.job
        messages = self.opening()
        thinks = await developer_tools.thinking_supported(job.model)
        started, budget = time.monotonic(), None
        while True:
            if budget is None:
                if self.turns >= MAX_TURNS:
                    budget = 'turns'
                elif _size(messages) > CONTEXT_BYTES:
                    budget = 'context'
                elif time.monotonic() - started > WALL_LIMIT_S:
                    budget = 'time'
                if budget:
                    label = {'turns': 'turn'}.get(budget, budget)
                    messages.append({'role': 'user', 'content': f'Your {label} budget is used up. Call report now '
                                     'with what you found and what you could not establish.'})
            forced = budget is not None
            tools = [REPORT] if forced else self.tools()
            generator = lambda model, view, timeout: job.chat(
                model, view, tools, timeout=timeout, think=thinks and not forced,
                num_predict=OUTPUT_TOKENS, num_ctx=developer_tools.num_ctx_for(model), model_sampling=True,
                think_budget=THINK_BUDGET_BYTES)
            self.turns += 1
            try:
                reply, _ = await job.generation(generator, messages)
            except TimeoutError as error:
                if str(error) == 'developer_deadline':
                    raise
                return _refusal('subagent_' + (str(error) or 'timeout'))
            except ValueError as error:
                if str(error) in ('project_context_too_large', 'host_support_changed'):
                    raise
                return _refusal('subagent_' + str(error))
            calls = reply.get('tool_calls') or []
            reported = next((c for c in calls if (c.get('function') or {}).get('name') == 'report'), None)
            if reported is not None:
                return self.answer((reported['function'].get('arguments') or {}), budget)
            if not calls:
                text = (reply.get('content') or '').strip()
                if text:
                    return self.answer({'result': text}, budget)
                if forced:
                    return _refusal('subagent_no_report')
                messages.append({'role': 'user', 'content': 'No tool was called. Continue, or call report.'})
                continue
            if forced:
                return _refusal('subagent_no_report')
            messages.append({'role': 'assistant', 'content': reply.get('content') or '', 'tool_calls': calls,
                             **({'thinking': reply['thinking']} if reply.get('thinking') else {})})
            for index, item in enumerate(calls):
                messages.append({'role': 'tool', 'tool_name': (item.get('function') or {}).get('name', ''),
                                 'content': json.dumps(await self.execute(item, index), ensure_ascii=False)})

    async def execute(self, item, index):
        function = item.get('function') if isinstance(item, dict) else None
        name = function.get('name') if isinstance(function, dict) else ''
        if index >= MAX_CALLS_PER_TURN:
            return _refusal('not_executed', detail=f'at most {MAX_CALLS_PER_TURN} calls per turn')
        if name not in self.allowed:
            return _refusal('not_allowed_for_subagent', tools=[*self.allowed, 'report'])
        try:
            arguments = self.job.tool_arguments(name, function.get('arguments', {}))
        except ValueError as error:
            return _refusal(str(error))
        result, _ = await self.job.call_tool(name, arguments, self.parent_turn)
        self.job.live('step', f'  aiuto · {name}')
        return result

    def answer(self, arguments, budget):
        text = arguments.get('result') if isinstance(arguments, dict) else None
        if isinstance(arguments, str):
            try:
                text = json.loads(arguments).get('result')
            except (ValueError, AttributeError):
                text = arguments
        if not isinstance(text, str) or not text.strip():
            return _refusal('subagent_empty_report')
        text = text.strip()
        return {'ok': True, 'result': text[:RESULT_CHARS],
                **({'truncated': True} if len(text) > RESULT_CHARS else {}),
                **({'budget_reached': budget} if budget else {})}
