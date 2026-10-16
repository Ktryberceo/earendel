"""Host-owned static REA schemas, source references and inert report export.

This module performs no inference, target execution, filesystem reads or upload.
The caller supplies bytes through its already-authorized no-follow workspace reader.
Evidence JSON is retained completely; display prose is never execution authority.
"""
import copy
import hashlib
import html
import io
import json
import re
import unicodedata
import zipfile

CAPABILITY = 'rea.static.feature/1.0.0'
MAX_RECORD_BYTES = 8 * 1024 * 1024
MAX_RECORDS_BYTES = 24 * 1024 * 1024
MAX_ZIP_BYTES = 32 * 1024 * 1024
REVIEW_TEXT_MAX_CHARS = 4096
SHA = re.compile(r'^[0-9a-f]{64}$')
REVIEW_FIELDS = ('feature_path_review', 'input_transformations_review', 'main_window_creation_review',
                 'main_window_document_load_call_review', 'main_window_preload_configuration_review',
                 'renderer_async_completion_review', 'renderer_result_property_use_review',
                 'disk_write_operations_review')
EVIDENCE_ID = re.compile(r'^ev_[0-9a-f]{64}$')
FIELDS = {'evidence_id', 'subject', 'provider', 'analysis_profile', 'predicate_type',
          'operation', 'parameters', 'raw_result', 'normalized_result', 'confidence',
          'authority', 'environment', 'limitations', 'relationship_coverage',
          'locations', 'evidence_links'}


def _json(value):
    try:
        return (json.dumps(value, ensure_ascii=False, allow_nan=False,
                           sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ValueError('invalid_evidence') from None


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def _path(value):
    if (not isinstance(value, str) or not value or len(value) > 512
            or value.startswith('/') or '\\' in value or ':' in value
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or unicodedata.normalize('NFC', value) != value
            or any(p in ('', '.', '..') for p in value.split('/'))):
        raise ValueError('invalid_evidence')
    return value


def validate_evidence(record):
    """Validate the public Evidence envelope, preserving every original field.

    REA itself authenticates semantic IDs when re-importing Evidence. Here IDs
    are syntax-checked and bound to retained records; the host hashes full JSON.
    This is not an independent implementation of REA's RFC8785 semantic digest.
    """
    if not isinstance(record, dict) or set(record) != FIELDS:
        raise ValueError('invalid_evidence')
    if not isinstance(record['evidence_id'], str) or not EVIDENCE_ID.fullmatch(record['evidence_id']):
        raise ValueError('invalid_evidence')
    for key in ('predicate_type', 'operation'):
        if not isinstance(record[key], str) or not record[key]:
            raise ValueError('invalid_evidence')
    provider = record['provider']
    if (not isinstance(provider, dict) or set(provider) != {'id', 'name', 'version'}
            or any(not isinstance(provider[k], str) or not provider[k] for k in ('id', 'name'))
            or provider['version'] is not None and not isinstance(provider['version'], str)):
        raise ValueError('invalid_evidence')
    if record['confidence'] not in ('observed', 'derived', 'inferred') or record['authority'] not in (
            'shipped-artifact', 'controlled-replay', 'historical-reference', 'external-service', 'analyst-inference'):
        raise ValueError('invalid_evidence')
    if not isinstance(record['parameters'], dict):
        raise ValueError('invalid_evidence')
    for key in ('limitations', 'locations', 'evidence_links'):
        if not isinstance(record[key], list):
            raise ValueError('invalid_evidence')
    if any(not isinstance(s, str) for s in record['limitations']):
        raise ValueError('invalid_evidence')
    if any(not isinstance(s, str) or not EVIDENCE_ID.fullmatch(s) for s in record['evidence_links']):
        raise ValueError('invalid_evidence')
    subject = record['subject']
    if subject is not None:
        if (not isinstance(subject, dict) or set(subject) != {'name', 'digest', 'local_path', 'format', 'architecture'}
                or not isinstance(subject['digest'], dict) or set(subject['digest']) != {'sha256'}
                or not isinstance(subject['digest']['sha256'], str) or not SHA.fullmatch(subject['digest']['sha256'])
                or any(not isinstance(subject[k], str) or not subject[k] for k in ('name', 'local_path', 'format'))
                or '\x00' in subject['local_path']):
            raise ValueError('invalid_evidence')
    profile = record['analysis_profile']
    if profile is not None and (not isinstance(profile, dict) or profile.get('provider') != provider):
        raise ValueError('invalid_evidence')
    if not isinstance(record['normalized_result'], dict):
        raise ValueError('invalid_evidence')
    if len(_json(record)) > MAX_RECORD_BYTES:
        raise ValueError('analysis_resource_limit')
    return record


def _records(records):
    values = list(records.values()) if isinstance(records, dict) else list(records)
    ids = set()
    total = 0
    for record in values:
        validate_evidence(record)
        if record['evidence_id'] in ids:
            raise ValueError('invalid_evidence')
        ids.add(record['evidence_id'])
        total += len(_json(record))
    if total > MAX_RECORDS_BYTES:
        raise ValueError('analysis_resource_limit')
    return values


def _graph(record):
    result = record['normalized_result']
    graph = result.get('graph')
    if not isinstance(graph, dict):
        return {'nodes': [], 'edges': []}
    if not isinstance(graph.get('nodes'), list) or not isinstance(graph.get('edges'), list):
        raise ValueError('invalid_evidence')
    return graph


def seed_candidates(application, view=None):
    """Only graph-derived literal channels/API/module/node IDs can be selected."""
    validate_evidence(application)
    if view is not None:
        validate_evidence(view)
    found, seen = [], set()
    for node in _graph(application)['nodes']:
        if not isinstance(node, dict) or not re.fullmatch(r'jag_node_[0-9a-f]{64}', node.get('node_id', '')):
            raise ValueError('invalid_evidence')
        kind = node.get('kind')
        identity = node.get('identity') or {}
        value, seed_kind = None, None
        # artifact-local-key.key is often a composite identity such as
        # "main:handle:<channel>:3:39-5:1", not the literal trace seed.
        # Prefer the parser's real channel/API property irrespective of identity.
        for observation in node.get('observations', []):
            properties = observation.get('properties', {})
            if kind in ('ipc-channel', 'ipc-handler') and isinstance(properties.get('channel'), str):
                value, seed_kind = properties['channel'], 'channel'
                break
            if kind == 'context-bridge-api' and isinstance(properties.get('api_key'), str):
                value, seed_kind = properties['api_key'], 'api'
                break
        # Older records can encode a literal channel directly as their key.
        # Accept that only for the channel-specific namespace, never handlers.
        if value is None and kind == 'ipc-channel' and identity.get('namespace') == 'electron-ipc-channel':
            value, seed_kind = identity.get('key'), 'channel'
        if not isinstance(value, str) or seed_kind is None:
            value, seed_kind = node['node_id'], 'node-id'
        key = seed_kind, value
        if key in seen:
            continue
        seen.add(key)
        label = next((o['label'] for o in node.get('observations', [])
                      if isinstance(o.get('label'), str)), value)
        found.append({'candidate_id': 's' + str(len(found) + 1),
                      'seed': {'kind': seed_kind, 'value': value, 'match': 'exact', 'case_sensitive': True},
                      'evidence_id': application['evidence_id'], 'node_id': node['node_id'], 'label': label})
    return found


def seed_schema(candidates):
    ids = [row['candidate_id'] for row in candidates]
    return {'type': 'object', 'additionalProperties': False,
            'properties': {'candidate_id': {'type': 'string', 'enum': ids + ['']},
                           'found': {'type': 'boolean'}}, 'required': ['candidate_id', 'found']}


def _range_coordinates(value):
    if not isinstance(value, dict) or set(value) != {'kind', 'source', 'start', 'end'}:
        raise ValueError('invalid_evidence')
    for key in ('start', 'end'):
        point = value[key]
        if (not isinstance(point, dict) or set(point) != {'line', 'column'}
                or type(point['line']) is not int or point['line'] < 1
                or type(point['column']) is not int or point['column'] < 0):
            raise ValueError('invalid_evidence')
    if (value['end']['line'], value['end']['column']) < (value['start']['line'], value['start']['column']):
        raise ValueError('invalid_evidence')
    return value['source'], value['start']['line'], value['end']['line']


def source_citations(source_rows, read_fn, evidence_records):
    """Hash authorized source bytes and project real graph ranges onto them.

    Direct source references are explicitly separate from graph observations.
    Their whole-file line ranges support honest inference when REA has no edge.
    """
    records = _records(evidence_records)
    if not records:
        raise ValueError('invalid_evidence')
    sources, seen = {}, set()
    if not isinstance(source_rows, list) or len(source_rows) > 128:
        raise ValueError('analysis_resource_limit')
    total_source_bytes = 0
    for row in source_rows:
        if not isinstance(row, dict):
            raise ValueError('invalid_evidence')
        path = _path(row.get('path'))
        alias = path.casefold()
        if alias in seen:
            raise ValueError('invalid_evidence')
        seen.add(alias)
        digest = row.get('sha256')
        if not isinstance(digest, str) or not SHA.fullmatch(digest):
            raise ValueError('invalid_evidence')
        raw = read_fn(path)
        if not isinstance(raw, bytes) or _sha(raw) != digest:
            raise ValueError('project_changed')
        total_source_bytes += len(raw)
        if len(raw) > 128 * 1024 or total_source_bytes > 1024 * 1024:
            raise ValueError('analysis_resource_limit')
        try:
            text = raw.decode('utf-8')
        except UnicodeError:
            raise ValueError('invalid_evidence') from None
        if '\x00' in text:
            raise ValueError('invalid_evidence')
        # splitlines(keepends=True) retains exact line bytes, including CRLF.
        sources[path] = (digest, text.splitlines(keepends=True))
    refs, keys = [], set()

    def add(record, path, start, end, kind, fact=None, source_range=None, **ids):
        _path(path)
        if path not in sources:
            raise ValueError('invalid_evidence')
        digest, lines = sources[path]
        # Babel/REA coordinates have an exclusive end. A complete module with
        # its final newline ends at (N+1,0), which is not a source line N+1.
        if source_range is not None:
            start_column = source_range.get('start', {}).get('column')
            end_column = source_range.get('end', {}).get('column')
            if type(start_column) is not int or type(end_column) is not int or min(start_column, end_column) < 0:
                raise ValueError('invalid_evidence')
            if end > start and end_column == 0:
                end -= 1
            for line_number, column in ((start, start_column), (source_range['end']['line'], end_column)):
                if line_number == len(lines) + 1 and column == 0 and lines and lines[-1].endswith(('\n', '\r')):
                    continue
                if not 1 <= line_number <= len(lines):
                    raise ValueError('invalid_evidence')
                content = lines[line_number - 1].rstrip('\r\n')
                if column > len(content.encode('utf-16-le')) // 2:
                    raise ValueError('invalid_evidence')
        if (type(start) is not int or type(end) is not int
                or start < 1 or end < start or end > len(lines)):
            raise ValueError('invalid_evidence')
        if fact and fact.get('artifact', {}).get('available'):
            if fact['artifact'].get('sha256') != digest:
                raise ValueError('invalid_evidence')
        key = (record['evidence_id'], path, start, end, *ids.values())
        if key in keys:
            return
        keys.add(key)
        # Direct source identity follows its validated path, independently of
        # how many graph spans REA emitted. Graph IDs retain their existing cN
        # sequence; canonical validators/export also accept older opaque IDs.
        citation_id = 'source:' + path if kind == 'source' else 'c' + str(len(refs) + 1)
        refs.append({'citation_id': citation_id, 'evidence_id': record['evidence_id'],
                     'kind': kind, 'path': path, 'start_line': start, 'end_line': end,
                     'sha256': digest, 'text': ''.join(lines[start - 1:end]),
                     'state': fact.get('state', 'unknown') if fact else 'source',
                     **({'source_range': source_range} if source_range is not None else {}), **ids})

    for record in records:
        graph = _graph(record)
        node_ids = {n.get('node_id') for n in graph['nodes'] if isinstance(n, dict)}
        for node in graph['nodes']:
            for observation in node.get('observations', []):
                fact = observation.get('evidence', {})
                location = fact.get('location', {})
                value = location.get('value', {}) if location.get('available') else {}
                if value.get('kind') == 'source-range':
                    add(record, *_range_coordinates(value),
                        'graph', fact, source_range=value, node_id=node['node_id'])
        for edge in graph['edges']:
            if edge.get('source_node_id') not in node_ids or edge.get('target_node_id') not in node_ids:
                raise ValueError('invalid_evidence')
            fact = edge.get('evidence', {})
            loc = fact.get('location', {})
            value = loc.get('value', {}) if loc.get('available') else {}
            if value.get('kind') == 'source-range':
                add(record, *_range_coordinates(value),
                    'graph', fact, source_range=value, edge_id=edge['edge_id'])
    for path, (_, lines) in sources.items():
        if lines:
            add(records[0], path, 1, len(lines), 'source')
    return refs


def semantic_review_projection(application, citations):
    """Project existing REA syntax, preserving qualifications rather than judging prose.

    Table indices are reversible through provenance. No source is parsed or
    executed; ranges use REA/Babel UTF-16 columns, not Python character indices.
    Omitted graph material remains in the complete original Evidence.
    """
    validate_evidence(application)
    graph = application['normalized_result'].get('semantic_graph')
    provenance = {'application_evidence_id': application['evidence_id']}
    if graph is None:
        provenance.update(available=False, reason='semantic_graph_unavailable')
        return {'view': {'available': False, 'reason': 'semantic_graph_unavailable',
                         'limitations': ['Unavailable syntax metadata does not establish absence of operations.']},
                'provenance': provenance}
    try:
        if not isinstance(graph, dict) or graph['schema'] != 'JavaScriptSemanticRelationGraph':
            raise ValueError('invalid_evidence')
        normalized = application['normalized_result']
        if (not isinstance(graph['graph_id'], str) or not graph['graph_id']
                or graph['application_graph_id'] != normalized['graph']['graph_id']
                or graph['root_artifact_sha256'] != normalized['root_artifact_sha256']):
            raise ValueError('invalid_evidence')
        source_rows, sources = [], {}
        _review_inputs(citations, None)
        for row in citations:
            if row.get('kind') != 'source':
                continue
            path, text = _path(row['path']), row['text']
            if (path in sources or row.get('start_line', 1) != 1
                    or not isinstance(row.get('sha256'), str) or _sha(text.encode('utf-8')) != row['sha256']):
                raise ValueError('invalid_evidence')
            # JavaScript line terminators and UTF-16 boundaries, including EOF.
            boundaries = []
            for line in re.split(r'\r\n|[\n\r\u2028\u2029]', text):
                columns, count = {0}, 0
                for char in line:
                    count += len(char.encode('utf-16-le')) // 2
                    columns.add(count)
                boundaries.append(columns)
            line_offsets, offset, previous = [0], 0, 0
            for newline in re.finditer(r'\r\n|[\n\r\u2028\u2029]', text):
                offset += len(text[previous:newline.end()].encode('utf-16-le'))
                line_offsets.append(offset)
                previous = newline.end()
            sources[path] = (len(source_rows), row['sha256'], boundaries,
                             text.encode('utf-16-le'), line_offsets)
            source_rows.append([row['citation_id'], path, row['sha256']])

        def indexed(rows, key):
            if not isinstance(rows, list):
                raise ValueError('invalid_evidence')
            result = {}
            for row in rows:
                identity = row[key]
                if not isinstance(identity, str) or not identity or identity in result:
                    raise ValueError('invalid_evidence')
                result[identity] = row
            return result

        nodes = indexed(graph['nodes'], 'node_id')
        contexts = indexed(graph['evidence_contexts'], 'context_id')
        unknowns = indexed(graph['unknowns'], 'unknown_id')
        if any(row['node_id'] not in nodes or not isinstance(row['candidate_node_ids'], list)
               or any(value not in nodes for value in row['candidate_node_ids']) for row in unknowns.values()):
            raise ValueError('invalid_evidence')
        if not isinstance(graph['relations'], list) or not isinstance(graph['limitations'], list):
            raise ValueError('invalid_evidence')
        if any(not isinstance(v, str) for v in graph['limitations']):
            raise ValueError('invalid_evidence')
        coverage = copy.deepcopy(graph['coverage'])
        if (not isinstance(coverage, dict) or not isinstance(coverage['status'], str)
                or type(coverage['truncated']) is not bool
                or any(type(coverage[k]) is not int or coverage[k] < 0
                       for k in ('omitted_nodes', 'omitted_relations'))
                or not isinstance(coverage['families'], list)):
            raise ValueError('invalid_evidence')
        omitted_coverage_ids = 0
        for family in coverage['families']:
            values = family.pop('unknown_ids', [])
            if not isinstance(values, list) or any(v not in unknowns for v in values):
                raise ValueError('invalid_evidence')
            omitted_coverage_ids += len(values)
        context_ids, context_rows = [], []

        def bound(evidence, path):
            location = evidence['location']
            value = location['value']
            if (location['available'] is not True or value['kind'] != 'source-range'
                    or value['source'] != path):
                raise ValueError('invalid_evidence')
            positions = [value[side] for side in ('start', 'end')]
            boundaries = sources[path][2]
            for pos in positions:
                if (type(pos['line']) is not int or type(pos['column']) is not int
                        or not 1 <= pos['line'] <= len(boundaries)
                        or pos['column'] not in boundaries[pos['line'] - 1]):
                    raise ValueError('invalid_evidence')
            coordinates = [pos[key] for pos in positions for key in ('line', 'column')]
            if tuple(coordinates[:2]) > tuple(coordinates[2:]):
                raise ValueError('invalid_evidence')
            context_id = evidence['context_id']
            context = contexts[context_id]
            if (context['artifact']['available'] is not True
                    or context['artifact']['sha256'] != sources[path][1]
                    or any(not isinstance(context[k], str) or not context[k]
                           for k in ('authority', 'state', 'confidence'))
                    or not isinstance(context['coverage'], dict)
                    or not isinstance(context['limitations'], list)
                    or any(not isinstance(v, str) for v in context['limitations'])):
                raise ValueError('invalid_evidence')
            if context_id not in context_ids:
                context_ids.append(context_id)
                context_rows.append([copy.deepcopy(context[k]) for k in (
                    'authority', 'state', 'confidence', 'artifact', 'coverage', 'limitations')])
            return coordinates, context_ids.index(context_id)

        selected, node_rows, unknown_rows, unknown_ids = [], [], [], []
        for node_id, node in nodes.items():
            props, identity = node['properties'], node['identity']
            if not isinstance(props, dict) or not isinstance(identity, dict):
                raise ValueError('invalid_evidence')
            if not ((node['kind'] == 'expression' and props.get('operation_kind') in ('read', 'write'))
                    or node['kind'] == 'task'):
                continue
            path = identity['module_path']
            location_path = node['evidence'].get('location', {}).get('value', {}).get('source')
            if path not in sources:
                if location_path in sources:
                    raise ValueError('invalid_evidence')
                continue
            coordinates, context_index = bound(node['evidence'], path)
            value = node['evidence']['location']['value']
            if (identity['artifact_sha256'] != sources[path][1]
                    or identity['source_range'] != {k: value[k] for k in ('start', 'end')}):
                raise ValueError('invalid_evidence')
            node_index = len(selected)
            selected.append(node_id)
            utf16, offsets = sources[path][3:]
            first, column, last, end_column = coordinates
            expression_text = utf16[offsets[first - 1] + column * 2:
                                    offsets[last - 1] + end_column * 2].decode('utf-16-le')
            node_rows.append([sources[path][0], coordinates, node['kind'], node.get('label'),
                              copy.deepcopy(props), context_index, expression_text])
            for unknown_id, unknown in unknowns.items():
                if unknown['node_id'] != node_id:
                    continue
                span, qualification = bound(unknown['evidence'], path)
                if (any(not isinstance(unknown[k], str) for k in ('family', 'reason', 'detail'))
                        or not isinstance(unknown['relation_kinds'], list)
                        or any(not isinstance(v, str) for v in unknown['relation_kinds'])
                        or not isinstance(unknown['candidate_node_ids'], list)
                        or any(v not in nodes for v in unknown['candidate_node_ids'])):
                    raise ValueError('invalid_evidence')
                unknown_ids.append(unknown_id)
                unknown_rows.append([node_index, *[copy.deepcopy(unknown[k]) for k in (
                    'family', 'relation_kinds', 'reason', 'detail', 'candidate_node_ids')], qualification, span])
        candidate_associations = sum(1 for unknown in unknowns.values() if unknown['node_id'] not in selected
                                     for candidate in unknown['candidate_node_ids'] if candidate in selected)
        descriptor = {'selected_nodes': len(selected), 'omitted_nodes': len(nodes) - len(selected),
            'omitted_relations': len(graph['relations']), 'retained_unknowns': len(unknown_ids),
            'omitted_unknowns': len(unknowns) - len(unknown_ids),
            'omitted_candidate_associations': candidate_associations,
            'omitted_coverage_unknown_ids': omitted_coverage_ids,
            'unknown_scope': 'Direct node ownership only; candidate associations and all relations omitted.',
            'scope': 'Read/write expression and task syntax only; no runtime, receiver resolution or absence inferred. '
                     'Original IDs and omitted graph material retained in provenance and complete Evidence.'}
        view = {'available': True, 'source_columns': ['citation_id', 'path', 'sha256'], 'sources': source_rows,
            'node_columns': ['source', 'range', 'kind', 'label', 'properties', 'context', 'expression_text'], 'nodes': node_rows,
            'unknown_columns': ['node', 'family', 'relation_kinds', 'reason', 'detail', 'candidate_nodes', 'context', 'range'],
            'unknowns': unknown_rows, 'context_columns': ['authority', 'state', 'confidence', 'artifact', 'coverage', 'limitations'],
            'contexts': context_rows, 'coverage': coverage, 'limitations': copy.deepcopy(graph['limitations']),
            'projection': descriptor}
        provenance.update(available=True, projection=copy.deepcopy(descriptor),
            semantic_graph_id=graph['graph_id'], semantic_graph_sha256=_sha(_json(graph)),
            hash_policy='SHA-256 of host canonical JSON with LF; complete original CLI bytes retained separately',
            node_ids=selected, unknown_ids=unknown_ids, context_ids=context_ids)
        return {'view': view, 'provenance': provenance}
    except (KeyError, TypeError, IndexError, UnicodeError, AttributeError):
        raise ValueError('invalid_evidence') from None


MAIN_REVIEWS = ('main_window_creation_review', 'main_window_document_load_call_review',
                'main_window_preload_configuration_review')
CALLER_REVIEWS = ('renderer_async_completion_review', 'renderer_result_property_use_review')
DISK_REVIEWS = ('disk_write_operations_review',)


def _review_inputs(citations, review_sources):
    """Only authorized source identity/coordinates; no source-content verdict."""
    sources, ids = {}, set()
    for row in citations:
        if (not isinstance(row, dict) or not isinstance(row.get('citation_id'), str)
                or not row['citation_id'] or row['citation_id'] in ids):
            raise ValueError('invalid_evidence')
        ids.add(row['citation_id'])
        if row.get('kind') != 'source':
            continue
        text = row.get('text')
        if not isinstance(text, str):
            raise ValueError('invalid_evidence')
        try:
            lines = [line.encode('utf-8') for line in text.splitlines(keepends=True)]
        except UnicodeError:
            raise ValueError('invalid_evidence') from None
        start = row.get('start_line', 1)
        end = row.get('end_line', start + len(lines) - 1) if type(start) is int else None
        if (type(start) is not int or type(end) is not int or start < 1
                or not lines or end - start + 1 != len(lines)):
            raise ValueError('invalid_evidence')
        sources[row['citation_id']] = (start, end, lines)
    if not sources:
        raise ValueError('invalid_evidence')
    if review_sources is None:
        review_sources = {}
    if not isinstance(review_sources, dict) or not set(review_sources).issubset(MAIN_REVIEWS + CALLER_REVIEWS + DISK_REVIEWS):
        raise ValueError('invalid_evidence')
    for values in review_sources.values():
        if (not isinstance(values, list) or not values
                or any(not isinstance(value, str) or value not in sources for value in values)
                or len(set(values)) != len(values)):
            raise ValueError('invalid_evidence')
    return sources, review_sources


def _materialize_source_range(value, allowed_ids, sources):
    if (not isinstance(value, dict) or set(value) != {'citation_id', 'start_line', 'end_line'}
            or not isinstance(value['citation_id'], str) or value['citation_id'] not in allowed_ids
            or type(value['start_line']) is not int or type(value['end_line']) is not int):
        raise ValueError('model_output_invalid')
    start, end, lines = sources[value['citation_id']]
    first, last = value['start_line'], value['end_line']
    if not start <= first <= last <= end:
        raise ValueError('model_output_invalid')
    raw = b''.join(lines[first - start:last - start + 1])
    if not raw or len(raw) > 2048 or not raw.decode('utf-8').strip():
        raise ValueError('model_output_invalid')
    return {'citation_id': value['citation_id'], 'expression': raw.decode('utf-8')}


def explanation_schema(citations, review_sources=None):
    sources, review_sources = _review_inputs(citations, review_sources)
    source_ids = list(sources)

    def range_schema(ids):
        maximum = max(sources[source_id][1] for source_id in ids)
        return {'type': 'object', 'additionalProperties': False, 'properties': {
            'citation_id': {'type': 'string', 'enum': list(ids)},
            'start_line': {'type': 'integer', 'minimum': 1, 'maximum': maximum},
            'end_line': {'type': 'integer', 'minimum': 1, 'maximum': maximum}},
            'required': ['citation_id', 'start_line', 'end_line']}

    def review_schema(name):
        # Assessment precedes model-selected coordinates; bytes come from source.
        return {'type': 'object', 'additionalProperties': False, 'properties': {
            'claim': {'type': 'object', 'additionalProperties': False, 'properties': {
                'type': {'type': 'string', 'enum': ['observation', 'inference', 'unknown']},
                'text': {'type': 'string', 'minLength': 1, 'maxLength': REVIEW_TEXT_MAX_CHARS}},
                'required': ['type', 'text']},
            'primary_source': range_schema(review_sources.get(name, source_ids)),
            'supporting_sources': {'type': 'array', 'minItems': 0, 'maxItems': 3,
                                   'items': range_schema(source_ids)}},
            'required': ['claim', 'primary_source', 'supporting_sources']}

    properties = {name: review_schema(name) for name in REVIEW_FIELDS}
    properties.update({
        # No item can occur in either mandatory empty array. Keep a valid
        # unconstrained item schema without unreachable claim definitions.
        'claims': {'type': 'array', 'minItems': 0, 'maxItems': 0, 'items': {}},
        'limitations': {'type': 'array', 'maxItems': 0, 'items': {}}})
    return {'type': 'object', 'additionalProperties': False, 'properties': properties,
            'required': [*REVIEW_FIELDS, 'claims', 'limitations']}


def validate_explanation(value, citations, review_sources=None, *, range_provenance=None):
    """Validate mandatory generic reviews and append their exact typed claims.

    This checks schema/references, never an oracle or the truth/completeness of
    prose. Return the existing bare canonical claim format for the ordinary
    validator/export path; reference expansion happens once at that boundary.
    """
    expected = {'claims', *REVIEW_FIELDS, 'limitations'}
    if (not isinstance(value, dict) or set(value) != expected
            or not isinstance(value['claims'], list) or value['claims']
            or not isinstance(value['limitations'], list) or value['limitations']):
        raise ValueError('model_output_invalid')
    sources, review_sources = _review_inputs(citations, review_sources)
    if range_provenance is not None and (not isinstance(range_provenance, dict) or range_provenance):
        raise ValueError('invalid_evidence')
    merged, selected_ranges = [], {}
    for key in REVIEW_FIELDS:
        review = value[key]
        if (not isinstance(review, dict) or set(review) != {'primary_source', 'supporting_sources', 'claim'}
                or not isinstance(review['claim'], dict)
                or set(review['claim']) != {'type', 'text'}
                or not isinstance(review['claim']['text'], str)
                or not 1 <= len(review['claim']['text']) <= REVIEW_TEXT_MAX_CHARS
                or not isinstance(review['supporting_sources'], list)
                or len(review['supporting_sources']) > 3):
            raise ValueError('model_output_invalid')
        primary = _materialize_source_range(review['primary_source'], review_sources.get(key, sources), sources)
        expressions = [primary, *(_materialize_source_range(item, sources, sources)
                                  for item in review['supporting_sources'])]
        citation_ids = list(dict.fromkeys(item['citation_id'] for item in expressions))
        merged.append({**review['claim'], 'citation_ids': citation_ids, 'source_expressions': expressions})
        selected_ranges[key] = {'primary_source': dict(review['primary_source']),
                               'supporting_sources': [dict(item) for item in review['supporting_sources']]}
    validate_claims({'claims': merged, 'limitations': value['limitations']}, citations)
    # Publish only after global validation; retain exactly the model's choices
    # without sharing mutable model objects or leaving partial failure state.
    if range_provenance is not None:
        range_provenance.update(selected_ranges)
    return {'claims': [{**row, 'citation_ids': list(row['citation_ids']),
                        **({'source_expressions': [dict(q) for q in row['source_expressions']]}
                           if 'source_expressions' in row else {})} for row in merged],
            'limitations': list(value['limitations'])}



def explanation_review_schema(review_name, citations, review_sources=None):
    """Return one fixed review schema, with the same host source binding."""
    if not isinstance(review_name, str) or review_name not in REVIEW_FIELDS:
        raise ValueError('invalid_evidence')
    return explanation_schema(citations, review_sources=review_sources)['properties'][review_name]


def validate_explanation_review(review_name, value, citations, review_sources=None):
    """Authenticate one raw review without judging or rewriting its prose.

    No placeholder reviews are created. The caller assembles the eight real
    model outputs and uses the unchanged full validator for final provenance.
    """
    if not isinstance(review_name, str) or review_name not in REVIEW_FIELDS:
        raise ValueError('invalid_evidence')
    sources, review_sources = _review_inputs(citations, review_sources)
    if (not isinstance(value, dict) or set(value) != {'primary_source', 'supporting_sources', 'claim'}
            or not isinstance(value['claim'], dict) or set(value['claim']) != {'type', 'text'}
            or not isinstance(value['claim']['text'], str)
            or not 1 <= len(value['claim']['text']) <= REVIEW_TEXT_MAX_CHARS
            or not isinstance(value['supporting_sources'], list) or len(value['supporting_sources']) > 3):
        raise ValueError('model_output_invalid')
    primary = _materialize_source_range(value['primary_source'], review_sources.get(review_name, sources), sources)
    expressions = [primary, *(_materialize_source_range(item, sources, sources)
                              for item in value['supporting_sources'])]
    citation_ids = list(dict.fromkeys(item['citation_id'] for item in expressions))
    validate_claims({'claims': [{**value['claim'], 'citation_ids': citation_ids,
                                'source_expressions': expressions}], 'limitations': []}, citations)
    return copy.deepcopy(value)



def named_explanation_review_schema(review_name, citations, review_sources=None):
    """Name the single expected review without changing its bare schema."""
    bare = explanation_review_schema(review_name, citations, review_sources=review_sources)
    return {'type': 'object', 'additionalProperties': False,
            'properties': {review_name: bare}, 'required': [review_name]}


def validate_named_explanation_review(review_name, value, citations, review_sources=None):
    """Return the exact validated wrapped review, with no renaming or repair."""
    if not isinstance(review_name, str) or review_name not in REVIEW_FIELDS:
        raise ValueError('invalid_evidence')
    if not isinstance(value, dict) or set(value) != {review_name}:
        raise ValueError('model_output_invalid')
    bare = validate_explanation_review(review_name, value[review_name], citations,
                                       review_sources=review_sources)
    return {review_name: bare}


def _validate_source_expressions(expressions, citation_ids, lookup):
    """Authenticate literal model quotes, never their interpretation or callee."""
    if not isinstance(expressions, list) or not 1 <= len(expressions) <= 4:
        raise ValueError('model_output_invalid')
    for quote in expressions:
        if (not isinstance(quote, dict) or set(quote) != {'citation_id', 'expression'}
                or not isinstance(quote['citation_id'], str)
                or quote['citation_id'] not in citation_ids
                or not isinstance(quote['expression'], str)
                or not 1 <= len(quote['expression']) <= 2048
                or not quote['expression'].strip()):
            raise ValueError('model_output_invalid')
        ref = lookup[quote['citation_id']]
        if (ref.get('kind') != 'source' or not isinstance(ref.get('text'), str)
                or quote['expression'] not in ref['text']):
            raise ValueError('model_output_invalid')


def validate_claims(value, citations):
    lookup = {row['citation_id']: row for row in citations}
    if len(lookup) != len(citations):
        raise ValueError('invalid_evidence')
    if (not isinstance(value, dict) or set(value) != {'claims', 'limitations'}
            or not isinstance(value['claims'], list) or not 1 <= len(value['claims']) <= 32
            or not isinstance(value['limitations'], list) or len(value['limitations']) > 32
            or any(not isinstance(t, str) or not 1 <= len(t) <= 4096 for t in value['limitations'])):
        raise ValueError('model_output_invalid')
    claims = []
    for row in value['claims']:
        if (not isinstance(row, dict) or set(row) not in (
                {'type', 'text', 'citation_ids'}, {'type', 'text', 'citation_ids', 'source_expressions'})
                or row['type'] not in ('observation', 'inference', 'unknown')
                or not isinstance(row['text'], str) or not 1 <= len(row['text']) <= 4096
                or not isinstance(row['citation_ids'], list) or len(row['citation_ids']) > 16
                or any(not isinstance(c, str) or c not in lookup for c in row['citation_ids'])
                or len(set(row['citation_ids'])) != len(row['citation_ids'])
                or row['type'] != 'unknown' and not row['citation_ids']):
            raise ValueError('model_output_invalid')
        references = [lookup[c] for c in row['citation_ids']]
        if 'source_expressions' in row:
            if not row['citation_ids'] or any(ref.get('kind') != 'source' for ref in references):
                raise ValueError('model_output_invalid')
            _validate_source_expressions(row['source_expressions'], row['citation_ids'], lookup)
        if row['type'] == 'observation' and any(
                ref.get('kind') == 'graph' and ref.get('state') != 'observed' for ref in references):
            raise ValueError('model_output_invalid')
        claims.append({**row, 'references': references})
    return {'claims': claims, 'limitations': list(value['limitations'])}


def _inert(value):
    # All target/model text becomes escaped plain text: no HTML, links, fences,
    # image fetches, autolinks, headings or executable Markdown destinations.
    value = html.escape(str(value), quote=True)
    return re.sub(r'([\\`*_{}\[\]()!#|>+\-.])', r'\\\1', value)


def export_report(metadata, records, claims, citations, *, raw_records=None):
    """Build an in-memory ZIP; only authenticated upload can publish success.

    raw_records carries the exact complete CLI stdout bytes collected by the
    adapter. When supplied, every record must match and its original whitespace
    and encoding are retained verbatim; manifest hashes commit those raw bytes.
    The ZIP's own digest is returned externally, never placed inside itself.
    Manifest hashes cover every other member (manifest cannot hash itself).
    """
    if not isinstance(metadata, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', metadata.get('job_id', '')):
        raise ValueError('invalid_evidence')
    if not isinstance(records, dict) or not set(records).issubset({'application', 'view', 'trace'}):
        raise ValueError('invalid_evidence')
    _records(records)
    if raw_records is not None:
        if not isinstance(raw_records, dict) or set(raw_records) != set(records):
            raise ValueError('invalid_evidence')
        total_raw = 0
        for key, raw in raw_records.items():
            if not isinstance(raw, bytes):
                raise ValueError('invalid_evidence')
            total_raw += len(raw)
            if len(raw) > MAX_RECORD_BYTES or total_raw > MAX_RECORDS_BYTES:
                raise ValueError('analysis_resource_limit')
            try:
                original = json.loads(raw)
            except (ValueError, UnicodeError, RecursionError):
                raise ValueError('invalid_evidence') from None
            if original != records[key]:
                raise ValueError('invalid_evidence')
    clean = {'claims': [{**{k: row[k] for k in ('type', 'text', 'citation_ids')},
                         **({'source_expressions': row['source_expressions']}
                            if 'source_expressions' in row else {})}
                        for row in claims['claims']], 'limitations': claims['limitations']}
    validated = validate_claims(clean, citations)
    used = {c for row in validated['claims'] for c in row['citation_ids']}
    selected = [row for row in citations if row['citation_id'] in used]
    record_ids = {r['evidence_id'] for r in records.values()}
    members, evidence_rows, source_members = {}, [], []
    for key, record in records.items():
        name = 'evidence/' + key + '.json'
        members[name] = raw_records[key] if raw_records is not None else _json(record)
        evidence_rows.append({'evidence_id': record['evidence_id'], 'file': name,
                              'sha256': _sha(members[name])})
    for ref in selected:
        path = _path(ref['path'])
        if (type(ref.get('start_line')) is not int or type(ref.get('end_line')) is not int
                or ref['start_line'] < 1 or ref['end_line'] < ref['start_line']
                or ref.get('kind') not in ('source', 'graph')
                or not isinstance(ref.get('text'), str)
                or len(ref['text'].splitlines(keepends=True)) != ref['end_line'] - ref['start_line'] + 1):
            raise ValueError('invalid_evidence')
        matching_record = next((r for r in records.values() if r['evidence_id'] == ref['evidence_id']), None)
        if matching_record and ref['kind'] == 'graph':
            graph = _graph(matching_record)
            if ('node_id' in ref and not any(n.get('node_id') == ref['node_id'] for n in graph['nodes'])
                    or 'edge_id' in ref and not any(e.get('edge_id') == ref['edge_id'] for e in graph['edges'])
                    or not any(k in ref for k in ('node_id', 'edge_id'))):
                raise ValueError('invalid_evidence')
        if ref['evidence_id'] not in record_ids or not SHA.fullmatch(ref['sha256']):
            raise ValueError('invalid_evidence')
        # One separately labelled excerpt per citation; never copy uncited file
        # bytes or concatenate ranges while pretending to preserve source lines.
        name = 'sources/' + path + '.L' + str(ref['start_line']) + '-' + str(ref['end_line']) + '.txt'
        raw = ref['text'].encode('utf-8')
        if name in members and members[name] != raw:
            raise ValueError('invalid_evidence')
        members[name] = raw
        source_members.append({**ref, 'file': name, 'excerpt_sha256': _sha(raw)})
    lines = ['# Rapporto REA statico', '',
             '> REA sperimentale: le spiegazioni possono contenere errori o citazioni insufficienti. Verifica le affermazioni sui sorgenti; l’integrità di questo rapporto non ne certifica la correttezza.', '',
             'Domanda: ' + _inert(metadata.get('question', '')), '',
             'Analisi di sorgenti senza esecuzione del target. Le citazioni descrivono dati statici,',
             'non provano salvataggio di file o funzionamento runtime.', '']
    for kind, title in [('observation', 'Osservazioni statiche'), ('inference', 'Inferenze'), ('unknown', 'Incognite')]:
        lines += ['## ' + title, '']
        for row in validated['claims']:
            if row['type'] == kind:
                lines += ['- ' + _inert(row['text']) + ' (' + ', '.join(row['citation_ids']) + ')']
                for quote in row.get('source_expressions', []):
                    label = ('Estratto del sorgente materializzato da righe scelte dal modello'
                             if metadata.get('model_source_ranges') else 'Estratto letterale del modello')
                    lines += ['  ' + label + ' (' + _inert(quote['citation_id'])
                              + '): ' + _inert(quote['expression'])]
        lines.append('')
    lines += ['## Limiti', ''] + ['- ' + _inert(t) for t in validated['limitations']]
    lines += ['', '## Riferimenti', '']
    for ref in selected:
        lines.append('- ' + ref['citation_id'] + ': ' + _inert(ref['evidence_id']) + '; '
                     + _inert(ref['path']) + ':' + str(ref['start_line']) + '-' + str(ref['end_line'])
                     + '; SHA-256 ' + ref['sha256'] + '; ' + ref['kind'] + '.')
    lines += ['', '## Procedura', '',
              'Importazione controllata → analisi REA locale → selezione seed → trace → spiegazione verificata.',
              'Prontezza, confinamento e identificativi del job sono nel manifest; questo ZIP non attesta un Save nativo.', '']
    members['rapporto.md'] = '\n'.join(lines).encode('utf-8')
    manifest = {'schema': 'earendel.rea.report/1', 'capability': CAPABILITY,
                'metadata': metadata, 'claims': validated, 'citations': source_members,
                'evidence': evidence_rows,
                'files': [{'path': name, 'bytes': len(raw), 'sha256': _sha(raw)}
                          for name, raw in sorted(members.items())],
                'manifest_hash_policy': 'manifest.json excluded to avoid self-reference; ZIP SHA-256 in external receipt'}
    members['manifest.json'] = _json(manifest)
    if sum(map(len, members.values())) > MAX_ZIP_BYTES:
        raise ValueError('analysis_resource_limit')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, raw in sorted(members.items()):
            _path(name)
            info = zipfile.ZipInfo(name, date_time=(2026, 10, 15, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, raw)
    payload = output.getvalue()
    if len(payload) > MAX_ZIP_BYTES:
        raise ValueError('analysis_resource_limit')
    return {'payload': payload, 'sha256': _sha(payload),
            'name': 'analisi-rea-' + metadata['job_id'] + '.zip',
            'sources': source_members, 'manifest': manifest}
