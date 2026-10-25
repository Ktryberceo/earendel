"""Differential test of rea_job (Python) against the Rust job, driven by scripted model answers.

Each scenario is pure data (seeded): target sources, the synthetic adapter's evidence (graphs with
roles, handles, ranges, semantic graphs), import receipts, job options (named reviews, aggregate
with thinking on/off, presence penalty) and a script of model answers per call: selections,
valid or invalid reviews derived from the request's own schema, wrong names, ValueError with
response_value, TimeoutError, CancelledError, a validator that is never called. Two processes run
the same scenarios, one with the unchanged Python module, one with rea_contract and rea_job in
Rust (shim + glue); the clock is fixed, so job ids and ZIP bytes are reproducible. Compared per
scenario: every generator call (messages, schema in insertion order, kwargs, timeout), every
validator outcome, notifications, the result (manifest, claims, ZIP bytes) or the exception, the
history, metrics, private raw evidence, model_* audit attributes, explanation metadata and the
adapter's close calls.

    python3 -B tests/rust_port/rea/job_diff.py --count 2000 [--seed 5]
"""
import argparse
import asyncio
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent), str(ROOT / 'scripts'), str(ROOT / 'tests')]

REVIEWS = ('feature_path_review', 'input_transformations_review', 'main_window_creation_review',
           'main_window_document_load_call_review', 'main_window_preload_configuration_review',
           'renderer_async_completion_review', 'renderer_result_property_use_review',
           'disk_write_operations_review')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def record(normalized, letter):
    return {'evidence_id': 'ev_' + letter * 64, 'subject': None,
            'provider': {'id': 'static', 'name': 'Static', 'version': '6.5.0'},
            'analysis_profile': None, 'predicate_type': 'rea.analysis',
            'operation': 'analyze_javascript_application', 'parameters': {},
            'raw_result': None, 'normalized_result': normalized,
            'confidence': 'observed', 'authority': 'shipped-artifact',
            'environment': None, 'limitations': ['Static, not runtime'],
            'relationship_coverage': None, 'locations': [], 'evidence_links': []}


SOURCES = [
    'exports.normalize = value => String(value).trim();\n',
    'const { ipcMain } = require("electron");\r\nipcMain.handle("note:export", (_e, input) => input.trim());\r\n',
    'contextBridge.exposeInMainWorld("api", { read: () => ipcRenderer.invoke("note:export") });\n',
    'async function consume() { const r = await window.api.read(); display(r.title); }\n// ``` fence ```` run\n',
    'const v = "🪐 è";\nleft.value = right.value;\n',
    'line one\nline two\nline three\n',
]


def scenario(rng, index):
    names = rng.sample(['main.cjs', 'preload.js', 'renderer.js', 'src/note.cjs', 'ui/index.js'], rng.randint(1, 3))
    files = {name: rng.choice(SOURCES) for name in names}
    rows = [{'path': p, 'bytes': len(t.encode()), 'sha256': sha(t.encode())} for p, t in files.items()]
    node_ids = ['jag_node_' + c * 64 for c in 'bcde'[:rng.randint(1, 4)]]
    nodes = []
    for i, nid in enumerate(node_ids):
        kind = rng.choice(['ipc-channel', 'ipc-handler', 'context-bridge-api', 'electron-main', 'electron-renderer',
                           'javascript-asset', 'module'])
        path = rng.choice(names)
        lines = files[path].splitlines(keepends=True)
        observation = {'label': rng.choice(['note:export', 'api', 'boot.js', 'x']),
                       'properties': rng.choice([{'channel': 'note:export'}, {'api_key': 'api'},
                                                 {'resolved_path': path, 'resolution_status': 'resolved'},
                                                 {'path': path, 'file_kind': 'javascript', 'bytes': len(files[path].encode())}, {}]),
                       'evidence': {'state': rng.choice(['observed', 'inferred', 'unknown']),
                                    'artifact': {'available': True, 'sha256': sha(files[path].encode())}}}
        if rng.random() < 0.6:
            end_line = rng.randint(1, len(lines) + 1)
            observation['evidence']['location'] = {'available': True, 'value': {
                'kind': 'source-range', 'source': path, 'start': {'line': 1, 'column': 0},
                'end': {'line': end_line, 'column': 0 if end_line > len(lines) else rng.choice([0, 1, 5])}}}
        node = {'node_id': nid, 'kind': kind, 'identity': rng.choice([{'strategy': 'k', 'key': 'note:export'},
                {'namespace': 'electron-ipc-channel', 'key': 'chan'}, {'sha256': sha(files[path].encode())}]),
                'observations': [observation] if rng.random() < 0.9 else []}
        nodes.append(node)
    edges = []
    for i in range(rng.randint(0, 3)):
        a, b = rng.choice(node_ids), rng.choice(node_ids)
        edge = {'edge_id': f'edge-{i}', 'source_node_id': a, 'target_node_id': b,
                'relation': rng.choice(['handles', 'invokes', 'contains', 'imports', 'loads', 'calls']),
                'properties': rng.choice([{}, {'resolved_path': rng.choice(names), 'resolution_status': 'resolved'}]),
                'evidence': {'state': rng.choice(['observed', 'inferred']), 'authority': 'static'}}
        edges.append(edge)
    graph = {'graph_id': 'jag_' + 'e' * 64, 'nodes': nodes, 'edges': edges}
    application = record({'graph': graph, 'root_artifact_sha256': 'f' * 64}, 'a')
    trace_extra = rng.choice([{}, {'source_evidence_id': 'ev_' + 'a' * 64, 'source_graph_id': 'jag_' + 'e' * 64},
                              {'source_evidence_id': 'ev_' + '9' * 64, 'source_graph_id': 'x'}])
    mode = rng.choice(['named', 'named', 'presence', 'aggregate_true', 'aggregate_false', 'thinking_named'])
    calls = []
    for k in range(10):
        roll = rng.random()
        action = ('valid' if roll < 0.8 else 'invalid_range' if roll < 0.85 else 'wrong_name' if roll < 0.88
                  else 'raise_value' if roll < 0.92 else 'raise_timeout' if roll < 0.95 else 'cancel' if roll < 0.97
                  else 'skip_validator')
        calls.append(action)
    calls[0] = rng.choice(['select', 'select', 'select', 'select_none', 'select_bad', 'raise_value'])
    return {'index': index, 'files': files, 'rows': rows, 'application': application,
            'view': record({'summary': {'nodes': len(nodes)}}, 'b'), 'trace_extra': trace_extra,
            'receipt': {'files': rows} if rng.random() < 0.95 else {'files': []},
            'raw_pad': rng.choice([' \n', '', '\r\n\t']), 'mode': mode, 'calls': calls,
            'question': rng.choice(['spiega normalize.', 'Explain the export feature 🪐', 'chi chiama chi?']),
            'semantic': rng.random() < 0.3, 'answer_seed': rng.randrange(1 << 30),
            'adapter_paths': rng.random() < 0.9}


def answer_for(schema, action, rng):
    props = schema.get('properties', {})
    if 'candidate_id' in props:
        ids = [c for c in props['candidate_id']['enum'] if c]
        if action == 'select_none' or not ids:
            return {'candidate_id': '', 'found': False}
        if action == 'select_bad':
            return {'candidate_id': 'zz', 'found': True}
        return {'candidate_id': rng.choice(ids), 'found': True}

    def review(branch):
        primary = branch['properties']['primary_source']['properties']
        cid = rng.choice(primary['citation_id']['enum'])
        # The schema bounds every source by the longest; line 1 exists in every source.
        start = 1
        end = rng.choice([1, 1, 1, 2, primary['end_line']['maximum']])
        if action == 'invalid_range':
            start = 0
        support = branch['properties']['supporting_sources']['items']['properties']
        supporting = [{'citation_id': rng.choice(support['citation_id']['enum']), 'start_line': 1, 'end_line': 1}
                      for _ in range(rng.randint(0, 2))]
        return {'claim': {'type': rng.choice(['observation', 'inference', 'unknown']), 'text': 'Synthetic ' + cid + ' è'},
                'primary_source': {'citation_id': cid, 'start_line': start, 'end_line': end},
                'supporting_sources': supporting}
    names = [n for n in props if n in REVIEWS]
    if len(names) == 1:
        name = names[0]
        if action == 'wrong_name':
            other = REVIEWS[(REVIEWS.index(name) + 1) % len(REVIEWS)]
            return {other: review(props[name])}
        return {name: review(props[name])}
    value = {name: review(props[name]) for name in names}
    value.update(claims=[], limitations=[])
    return value


class FakeTime:
    def monotonic(self):
        return 1000.0

    def time_ns(self):
        return 1761400000000000000


def build(spec, rea_job, transcript):
    rng = random.Random(spec['answer_seed'])
    files = spec['files']
    workspace = SimpleNamespace(list_files=lambda: copy.deepcopy(spec['rows']), read_file=lambda path: files[path])

    class Adapter:
        closes = 0

        def __init__(self, workspace, job_id, cancel_event=None):
            self.source_rows = workspace.list_files()
            self.source_fingerprint = 'f' * 64
            self.tool_manifest = {'kind': 'job-diff'}
            self.confinement_proof = {'kind': 'job-diff'}
            self.cleanup_proof = {'kind': 'job-diff'}
            self.records, self._records = [], {}
            if spec['adapter_paths']:
                self.scratch, self.tool_root = Path('/private/var/job-diff/scratch'), Path('/opt/job-diff/tools')

        def read_record(self, name):
            return (spec['raw_pad'] + json.dumps(self._records[name], ensure_ascii=False, indent=1) + '\n').encode()

        def save(self, name, value):
            self._records[name] = value
            raw = self.read_record(name)
            self.records = [r for r in self.records if r['command'] != name] + [{
                'command': name, 'complete': True, 'exit_code': 0, 'bytes': len(raw), 'sha256': sha(raw),
                'evidence_id': value['evidence_id'],
                'argv': ['/private/var/job-diff/scratch/x', '/opt/job-diff/tools/node', name]}]
            return value

        async def prepare(self):
            transcript.append(['prepare'])

        async def analyze(self):
            return self.save('application', copy.deepcopy(spec['application']))

        async def view(self, application):
            return self.save('view', copy.deepcopy(spec['view']))

        async def trace(self, application, seed):
            value = record({'seed_matches': [{'node_id': spec['application']['normalized_result']['graph']['nodes'][0]['node_id']}],
                            'seed': seed, **spec['trace_extra']}, 'c')
            return self.save('trace', value)

        async def close(self):
            type(self).closes += 1
            transcript.append(['close'])

    calls = list(spec['calls'])

    async def generator(model, messages, schema, validator, timeout=None, **kwargs):
        index = len([t for t in transcript if t[0] == 'generate'])
        action = calls[index] if index < len(calls) else 'valid'
        transcript.append(['generate', sha(json.dumps(messages, ensure_ascii=False).encode()),
                           sha(json.dumps(schema, ensure_ascii=False).encode()), repr(timeout), sorted(kwargs.items()), model])
        if action == 'raise_value':
            error = ValueError('model_output_invalid')
            error.response_value = {'scripted': index}
            error.metrics = {'scripted_metrics': index}
            raise error
        if action == 'raise_timeout':
            raise TimeoutError('local_model_timeout')
        if action == 'cancel':
            raise asyncio.CancelledError()
        value = answer_for(schema, action, rng)
        if action == 'skip_validator':
            return value, {'skipped': True}
        try:
            result = validator(value)
        except ValueError as error:
            transcript.append(['validator_raise', str(error)])
            error.response_value = value
            raise
        transcript.append(['validator_ok', json.dumps(result, ensure_ascii=False, sort_keys=True)])
        return result, {'unit': index}

    async def notify(text):
        transcript.append(['notify', text])

    from rea_intent import rea_request
    contract = rea_request({'user_message': 'Analizza staticamente il progetto progetto-123456789abc: ' + spec['question']})
    options = {'named': {}, 'presence': {'presence_penalty': 0},
               'aggregate_true': {'thinking': True, 'explanation_mode': 'aggregate-eight-reviews-v1', 'presence_penalty': 0},
               'aggregate_false': {'thinking': False, 'explanation_mode': 'aggregate-eight-reviews-v1'},
               'thinking_named': {'thinking': True}}[spec['mode']]
    return workspace, contract, spec['receipt'], generator, Adapter, notify, options


def normalize(value):
    if isinstance(value, bytes):
        return {'__bytes__': base64.b64encode(value).decode()}
    if isinstance(value, dict):
        return {str(k): normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(v) for v in value]
    if isinstance(value, float) and value != value:
        return 'nan'
    return value


ATTRS = ('history', 'model_metrics', 'private_raw_evidence', 'model_explanation_reviews', 'model_explanation_responses',
         'model_source_ranges', 'model_source_selection', 'model_review_sources', 'model_caller_sources',
         'model_context_projection', 'model_semantic_projection', 'model_semantic_operations', 'model_call_count',
         'cleanup_ok', 'model_receipt', 'model_explanation_aggregate_response', 'model_explanation_aggregate_received',
         'job_id', 'request_controls', 'generation_options', 'explanation_mode', 'model_question_projection')


async def run_one(spec, rea_job):
    transcript = []
    workspace, contract, receipt, generator, adapter, notify, options = build(spec, rea_job, transcript)
    out = {'index': spec['index']}
    semantic = {'view': {'available': True, 'nodes': [['read', 'x']]}, 'provenance': {'node_ids': ['n']}}
    with patch.object(rea_job, 'time', FakeTime()), \
            patch.object(rea_job, 'generate_structured', generator), \
            patch.object(rea_job, 'model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
            patch.object(rea_job.contract_api, 'semantic_review_projection', return_value=semantic) \
            if spec['semantic'] else patch.object(rea_job, 'MODEL_CALL_LIMIT', rea_job.MODEL_CALL_LIMIT):
        try:
            job = rea_job.ReaJob(workspace, contract, 'unit-model', import_receipt=receipt, notify=notify,
                                 generator=generator, adapter_factory=adapter, **options)
        except (ValueError, TypeError) as error:
            out['init'] = [type(error).__name__, str(error)]
            return out
        try:
            result = await job.run()
            out['result'] = normalize({k: v for k, v in result.items() if k != 'payload'})
            out['payload_sha256'] = sha(result['payload'])
        except BaseException as error:  # noqa: BLE001
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            # Built-in errors of malformed data compare by type; host reasons by message too.
            host = isinstance(error, (ValueError, TimeoutError)) and not isinstance(error, UnicodeError)
            out['raise'] = [type(error).__name__, str(error) if host else '']
        out['explanation_metadata'] = normalize(job.explanation_metadata())
        for name in ATTRS:
            out[name] = normalize(getattr(job, name))
    out['transcript'] = transcript
    out['closes'] = adapter.closes
    return out


def side(args):
    import rea_job
    if args.side == 'rust':
        import shim
        import glue
        replaced = shim.install(['rea_contract', 'rea_job'])
        replaced.update(glue.install())
        shim.rebind(replaced)
    rng = random.Random(args.seed)
    specs = [scenario(rng, i) for i in range(args.count)]
    with open(args.out, 'w', encoding='utf-8') as output:
        for spec in specs:
            output.write(json.dumps(asyncio.run(run_one(spec, rea_job)), ensure_ascii=False, sort_keys=False) + '\n')
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=2000)
    parser.add_argument('--seed', type=int, default=5)
    parser.add_argument('--side', choices=('python', 'rust'))
    parser.add_argument('--out')
    parser.add_argument('--scratch', default=os.environ.get('TMPDIR', '/tmp'))
    args = parser.parse_args()
    if args.side:
        return side(args)
    outs = {}
    for name in ('python', 'rust'):
        out = Path(args.scratch) / f'job-diff-{name}.jsonl'
        subprocess.run([sys.executable, '-B', __file__, '--side', name, '--out', str(out), '--count', str(args.count),
                        '--seed', str(args.seed)], check=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        outs[name] = [json.loads(line) for line in out.read_text(encoding='utf-8').splitlines()]
    differences, outcomes = [], {}
    for expected, actual in zip(outs['python'], outs['rust']):
        kind = 'init:' + expected['init'][1] if 'init' in expected else ('ok' if 'result' in expected else 'raise:' + ':'.join(expected['raise']))
        outcomes[kind] = outcomes.get(kind, 0) + 1
        if expected != actual:
            differences.append((expected, actual))
    for kind, n in sorted(outcomes.items(), key=lambda x: -x[1])[:20]:
        print(f'{n:8d}  {kind}')
    calls = sum(len([t for t in o.get('transcript', []) if t[0] == 'generate']) for o in outs['python'])
    print(f'{calls} generator calls')
    for expected, actual in differences[:5]:
        print('DIFF scenario', expected['index'])
        for key in sorted(set(expected) | set(actual)):
            if expected.get(key) != actual.get(key):
                print('  ', key, '\n     python:', repr(expected.get(key))[:900], '\n     rust:  ', repr(actual.get(key))[:900])
    print(f'{len(outs["python"])} scenarios, {len(differences)} differences')
    return 1 if differences or len(outs['python']) != len(outs['rust']) else 0


if __name__ == '__main__':
    sys.exit(main())
