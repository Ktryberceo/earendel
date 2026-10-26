#!/usr/bin/env python3
"""Earendel as an MCP tool: "build a verified program" for agents such as Hermes Agent.

    python3 scripts/earendel_mcp.py        # MCP over stdio (newline-delimited JSON-RPC 2.0)

Two tools, because a verified build takes tens of minutes and MCP clients time out tool calls:
`start_build` starts the same developer job the app and Arc Bench run (brief, tool loop,
acceptance by execution, mandatory checks, review) in a fresh project folder and returns at
once; `build_status` reports progress and, at the end, whether the host accepted the program.
`ok` is true only when Earendel's own checks accepted it; the caller's opinion never counts.
One build at a time (one model job per Mac, AGENTS.md); a second start is refused, not queued.

Environment: EARENDEL_MCP_MODEL (default Heavy), EARENDEL_PROJECTS_DIR (as the app).
No network beyond the local Ollama the job already uses; no tool accepts a path from the caller.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

PROTOCOL = '2025-06-18'
LANGUAGES = ('python', 'rust', 'node')
DEFAULT_MODEL = 'qwen3.6:35b-coding'
MAX_REQUEST = 20_000
PROGRESS_LINES = 20
TOOLS = [
    {'name': 'start_build',
     'description': ('Ask Earendel to build a small program on this Mac and verify it for real: it '
                     'builds, runs and tests the program and reviews it against the request with a '
                     'local model, offline. Returns a build_id at once; poll build_status. Takes '
                     '10-60 minutes. One build at a time.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['request', 'language'],
                     'properties': {
                         'request': {'type': 'string', 'description': 'The full request, as a person would write it.'},
                         'language': {'type': 'string', 'enum': list(LANGUAGES)},
                         'name': {'type': 'string', 'description': 'Optional short project name.'}}}},
    {'name': 'build_status',
     'description': ('Progress of a build started with start_build. When state is "done", ok is true '
                     'only if Earendel\'s host checks and review accepted the program; reason says why not.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['build_id'],
                     'properties': {'build_id': {'type': 'string'}}}},
]


def projects_root():
    base = Path(os.environ.get('EARENDEL_PROJECTS_DIR',
                               str(Path.home() / 'Library/Application Support/Earendel/Projects')))
    return base / 'mcp'


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:40] or 'program'


def run_developer_job(request, language, project, model, progress):
    """The app's developer job on `request` (route given by the caller, as bench/run.py does)."""
    import developer_intent
    import developer_runtime
    from developer_workspace import Workspace
    current = developer_intent._current({'user_message': request})
    body = {'user_message': request,
            'earendel_route': {'route': 'develop', 'runtime': language, 'graphical': False, 'desktop': False,
                               'file_format': '', 'task': '', 'source': 'mcp',
                               'text_sha256': hashlib.sha256((current or '').encode('utf-8')).hexdigest()}}
    contract = developer_intent.developer_request(body)
    if not contract or contract.get('skill_error'):
        return {'ok': False, 'reason': (contract or {}).get('skill_error') or 'request_not_selected'}

    async def main():
        workspace = Workspace(project)
        admission = await workspace.admission()
        if not admission.get('ok'):
            return {'ok': False, 'reason': f'workspace admission failed: {admission.get("reason")}'}

        async def notify(text):
            progress(text)
        job = developer_runtime.developer_job_class(contract)(workspace, contract, model, notify=notify)
        result = await job.run()
        return {'ok': bool(result.get('ok')), 'reason': result.get('reason')}
    return asyncio.run(main())


class Builds:
    """Background builds, one at a time. `runner(request, language, project, model, progress)`."""

    def __init__(self, runner=run_developer_job, root=None, model=None):
        self.runner, self.root = runner, root
        self.model = model or os.environ.get('EARENDEL_MCP_MODEL', DEFAULT_MODEL)
        self.lock, self.builds = threading.Lock(), {}

    def start(self, request, language, name=''):
        if not isinstance(request, str) or not request.strip() or len(request) > MAX_REQUEST:
            raise ValueError(f'request must be non-empty text of at most {MAX_REQUEST} characters')
        if language not in LANGUAGES:
            raise ValueError(f'language must be one of {", ".join(LANGUAGES)}')
        with self.lock:
            if any(build['state'] == 'running' for build in self.builds.values()):
                raise RuntimeError('another build is running; one model job at a time on this Mac')
            build_id = uuid.uuid4().hex[:12]
            project = (self.root or projects_root()) / f'{_slug(name or request)}-{build_id}'
            project.mkdir(parents=True)
            build = {'state': 'running', 'project': str(project), 'language': language, 'progress': [],
                     'started': time.time(), 'ok': None, 'reason': None}
            self.builds[build_id] = build
        threading.Thread(target=self._run, args=(build, request, language, project), daemon=True).start()
        return build_id

    def _run(self, build, request, language, project):
        def progress(text):
            with self.lock:
                build['progress'] = (build['progress'] + [str(text)[:300]])[-PROGRESS_LINES:]
        try:
            result = self.runner(request, language, project, self.model, progress)
            ok, reason = bool(result.get('ok')), result.get('reason')
        except Exception as error:  # the job's own failure is reported, never raised to the client
            ok, reason = False, f'{type(error).__name__}: {error}'[:300]
        with self.lock:
            build.update(state='done', ok=ok, reason=None if ok else (reason or 'not accepted'),
                         minutes=round((time.time() - build['started']) / 60, 1))

    def status(self, build_id):
        with self.lock:
            build = self.builds.get(build_id)
            if build is None:
                raise ValueError(f'unknown build_id: {str(build_id)[:40]!r}')
            report = {key: value for key, value in build.items() if key != 'started'}
        project = Path(report['project'])
        if report['state'] == 'done' and project.is_dir():
            report['files'] = sorted(str(path.relative_to(project)) for path in project.rglob('*')
                                     if path.is_file() and not any(part.startswith('.') or part in ('build', 'target')
                                                                   for part in path.relative_to(project).parts))[:50]
        return report


class Server:
    """MCP JSON-RPC handler; handle() returns the response dict, or None for notifications."""

    def __init__(self, builds=None):
        self.builds = builds or Builds()

    def handle(self, message):
        """Never raises: a malformed request gets a JSON-RPC error, the server stays up."""
        try:
            return self._handle(message)
        except Exception as error:
            ident = message.get('id') if isinstance(message, dict) else None
            return self._error(ident if isinstance(ident, (str, int)) else None, -32603,
                               f'internal error: {type(error).__name__}')

    def _handle(self, message):
        method, ident = message.get('method'), message.get('id')
        if ident is None:
            return None
        if not isinstance(ident, (str, int)) or isinstance(ident, bool):
            return self._error(None, -32600, 'id must be a string or an integer')
        if method == 'initialize':
            return self._result(ident, {'protocolVersion': PROTOCOL, 'capabilities': {'tools': {}},
                                        'serverInfo': {'name': 'earendel', 'version': '0.1'}})
        if method == 'ping':
            return self._result(ident, {})
        if method == 'tools/list':
            return self._result(ident, {'tools': TOOLS})
        if method == 'tools/call':
            params = message.get('params')
            if not isinstance(params, dict) or not isinstance(params.get('name'), str) \
                    or not isinstance(params.get('arguments', {}), dict):
                return self._error(ident, -32602, 'params must be {"name": string, "arguments": object}')
            return self._result(ident, self._call(params['name'], params.get('arguments') or {}))
        return self._error(ident, -32601, 'unknown method')

    def _call(self, name, args):
        try:
            if name == 'start_build':
                if not all(isinstance(args.get(key, ''), str) for key in ('request', 'language', 'name')):
                    raise ValueError('request, language and name must be strings')
                build_id = self.builds.start(args.get('request'), args.get('language'), args.get('name') or '')
                payload = {'build_id': build_id, 'state': 'running',
                           'next': 'call build_status with this build_id every few minutes'}
            elif name == 'build_status':
                if not isinstance(args.get('build_id'), str):
                    raise ValueError('build_id must be a string')
                payload = self.builds.status(args['build_id'])
            else:
                raise ValueError(f'unknown tool: {name}')
        except (ValueError, RuntimeError) as error:
            return {'content': [{'type': 'text', 'text': str(error)}], 'isError': True}
        return {'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False)}],
                'structuredContent': payload, 'isError': False}

    @staticmethod
    def _result(ident, result):
        return {'jsonrpc': '2.0', 'id': ident, 'result': result}

    @staticmethod
    def _error(ident, code, text):
        return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': text}}

    def serve(self, reader=None, writer=None):
        """Lines in (bytes or text), one JSON line out per request. Output is ASCII-escaped, so a
        lone surrogate echoed from the client cannot break the write."""
        reader = reader if reader is not None else sys.stdin.buffer
        writer = writer if writer is not None else sys.stdout
        for line in reader:
            try:
                text = line.decode('utf-8') if isinstance(line, bytes) else line
                if not text.strip():
                    continue
                message = json.loads(text)
            except (ValueError, RecursionError):  # bad UTF-8, bad JSON, too deep, too many digits
                response = self._error(None, -32700, 'parse error')
            else:
                response = self.handle(message) if isinstance(message, dict) else \
                    self._error(None, -32600, 'request must be a JSON object')
            if response is not None:
                writer.write(json.dumps(response) + '\n')
                writer.flush()


if __name__ == '__main__':
    Server().serve()
