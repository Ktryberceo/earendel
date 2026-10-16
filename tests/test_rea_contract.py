"""Real report/source validation without inference, services or target execution."""
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rea_contract as contract

REVIEW_FIELDS = ('feature_path_review', 'input_transformations_review', 'main_window_creation_review',
                 'main_window_document_load_call_review', 'main_window_preload_configuration_review',
                 'renderer_async_completion_review', 'renderer_result_property_use_review',
                 'disk_write_operations_review')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def record(normalized=None, letter='a'):
    return {'evidence_id': 'ev_' + letter * 64, 'subject': None,
            'provider': {'id': 'static', 'name': 'Static', 'version': '6.5.0'},
            'analysis_profile': None, 'predicate_type': 'rea.analysis',
            'operation': 'analyze_javascript_application', 'parameters': {},
            'raw_result': None, 'normalized_result': normalized or {},
            'confidence': 'observed', 'authority': 'shipped-artifact',
            'environment': None, 'limitations': ['Static, not runtime'],
            'relationship_coverage': None, 'locations': [], 'evidence_links': []}


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.source = b'function normalize(input) {\n  return String(input).trim() + "\\n";\n}\n'
        self.rows = [{'path': 'src/note.js', 'sha256': sha(self.source)}]
        self.fact = {'state': 'observed', 'artifact': {'available': True, 'sha256': sha(self.source)},
                     'location': {'available': True, 'value': {'kind': 'source-range', 'source': 'src/note.js',
                        'start': {'line': 1, 'column': 0}, 'end': {'line': 3, 'column': 1}}}}
        self.node = {'node_id': 'jag_node_' + 'b' * 64, 'kind': 'ipc-channel',
                     'identity': {'strategy': 'observation-fingerprint', 'scope': 'electron-ipc-channel'},
                     'observations': [{'label': 'test:channel', 'properties': {'channel': 'test:channel'}, 'evidence': self.fact}]}
        self.application = record({'graph': {'nodes': [self.node], 'edges': []},
                                   'coverage': {'status': 'partial'}})
        self.citations = contract.source_citations(self.rows, lambda _: self.source, [self.application])
        self.claims = {'claims': [{'type': 'observation', 'text': 'Normalizza il testo.',
                                  'citation_ids': ['c1']},
                                 {'type': 'unknown', 'text': 'Runtime non osservato.', 'citation_ids': []}],
                       'limitations': ['Copertura parziale.']}

    def test_real_ranges_hash_and_seed_schema_closed(self):
        self.assertEqual(self.citations[0]['text'].encode(), self.source)
        self.assertEqual(self.citations[0]['sha256'], sha(self.source))
        self.assertEqual(self.citations[0]['node_id'], self.node['node_id'])
        seeds = contract.seed_candidates(self.application)
        self.assertEqual(seeds[0]['seed'], {'kind': 'channel', 'value': 'test:channel',
                                           'match': 'exact', 'case_sensitive': True})
        self.assertEqual(contract.seed_schema(seeds)['properties']['candidate_id']['enum'], ['s1', ''])
        self.assertFalse(contract.explanation_schema(self.citations)['additionalProperties'])

    def test_mutated_source_wrong_hash_and_path_rejected(self):
        with self.assertRaisesRegex(ValueError, '^project_changed$'):
            contract.source_citations(self.rows, lambda _: self.source + b'changed', [self.application])
        for path in ('/etc/passwd', '../escape', 'x/../y', 'https://x', 'C:\\x', 'a//b', 'e\u0301.js'):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.source_citations([{'path': path, 'sha256': sha(self.source)}], lambda _: self.source, [self.application])
        bad = copy.deepcopy(self.application)
        bad['normalized_result']['graph']['nodes'][0]['observations'][0]['evidence']['artifact']['sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.source_citations(self.rows, lambda _: self.source, [bad])

    def test_source_ids_follow_validated_paths_not_graph_counts_or_record_order(self):
        other = 'const message = "è";\r\n// complete second line\r\n'.encode()
        files = {'src/note.js': self.source, 'ui/index.js': other}
        rows = [{'path': path, 'sha256': sha(raw)} for path, raw in files.items()]
        second = copy.deepcopy(self.application)
        second['evidence_id'] = 'ev_' + 'd' * 64
        records = [self.application, second]
        variants = [contract.source_citations(rows, files.__getitem__, records),
                    contract.source_citations(list(reversed(rows)), files.__getitem__, list(reversed(records)))]
        for refs in variants:
            self.assertEqual(len({ref['citation_id'] for ref in refs}), len(refs))
            graph = [ref for ref in refs if ref['kind'] == 'graph']
            self.assertEqual([ref['citation_id'] for ref in graph], ['c1', 'c2'])
            direct = {ref['path']: ref for ref in refs if ref['kind'] == 'source'}
            self.assertEqual(set(direct), set(files))
            for path, raw in files.items():
                self.assertEqual(direct[path]['citation_id'], 'source:' + path)
                self.assertEqual(direct[path]['text'].encode(), raw)
                self.assertEqual(direct[path]['sha256'], sha(raw))
        # A repeated identical record is still invalid; readable IDs do not
        # weaken the Evidence identity rule or manufacture duplicate sources.
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.source_citations(rows, files.__getitem__, [self.application, self.application])
        renamed = 'lib/renamed-note.js'
        renamed_record = copy.deepcopy(self.application)
        renamed_record['normalized_result']['graph']['nodes'][0]['observations'][0][
            'evidence']['location']['value']['source'] = renamed
        refs = contract.source_citations([{'path': renamed, 'sha256': sha(self.source)}],
                                        lambda _: self.source, [renamed_record])
        self.assertEqual([ref['citation_id'] for ref in refs], ['c1', 'source:' + renamed])
        self.assertEqual(refs[-1]['text'].encode(), self.source)

    def test_old_opaque_source_ids_remain_valid_in_canonical_32_claim_export(self):
        legacy = [{**self.citations[1], 'citation_id': 'c88'}]
        claim = {'type': 'observation', 'text': 'é' * 4096, 'citation_ids': ['c88'],
                 'source_expressions': [{'citation_id': 'c88', 'expression': 'String(input).trim()'}]}
        value = {'claims': [copy.deepcopy(claim) for _ in range(32)],
                 'limitations': ['Legacy canonical limit remains valid.']}
        normalized = contract.validate_claims(value, legacy)
        self.assertEqual(len(normalized['claims']), 32)
        raw = b' \n' + json.dumps(self.application, indent=3).encode() + b'\n\n'
        result = contract.export_report({'job_id': 'legacy-opaque'}, {'application': self.application},
            value, legacy, raw_records={'application': raw})
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(archive.read('evidence/application.json'), raw)
            self.assertEqual(archive.read('sources/src/note.js.L1-3.txt'), self.source)
            self.assertEqual(len(manifest['claims']['claims']), 32)
            self.assertEqual(manifest['claims']['limitations'], value['limitations'])
            self.assertEqual(manifest['citations'][0]['citation_id'], 'c88')
            self.assertTrue(all(row['text'] == claim['text'] for row in manifest['claims']['claims']))
            for stored in manifest['claims']['claims']:
                self.assertEqual(stored['citation_ids'], ['c88'])
                self.assertEqual(stored['source_expressions'], claim['source_expressions'])

    def test_bad_evidence_and_resource_limits_never_clipped(self):
        for mutate in (lambda r: r.pop('raw_result'), lambda r: r.update(evidence_id='made-up'),
                       lambda r: r.update(error='failed'), lambda r: r.update(confidence='certain'),
                       lambda r: r.update(normalized_result=None)):
            bad = copy.deepcopy(self.application)
            mutate(bad)
            with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.validate_evidence(bad)
        large = record({'data': 'x' * 65536})
        self.assertEqual(len(contract.validate_evidence(large)['normalized_result']['data']), 65536)
        with patch.object(contract, 'MAX_RECORD_BYTES', 30000), self.assertRaisesRegex(ValueError, '^analysis_resource_limit$'):
            contract.validate_evidence(large)

    def test_invalid_refs_and_inference_not_promoted(self):
        self.assertEqual(contract.validate_claims(self.claims, self.citations)['claims'][0]['references'][0]['path'], 'src/note.js')
        bad = copy.deepcopy(self.claims)
        bad['claims'][0]['citation_ids'] = ['invented']
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_claims(bad, self.citations)
        bad['claims'][0]['citation_ids'] = []
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_claims(bad, self.citations)
        citations = copy.deepcopy(self.citations)
        citations[0]['state'] = 'inferred'
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_claims(self.claims, citations)
        self.claims['claims'][0]['type'] = 'inference'
        self.assertEqual(contract.validate_claims(self.claims, citations)['claims'][0]['type'], 'inference')

    def test_invalid_graph_endpoint_and_out_of_range_are_rejected(self):
        for mutate in (lambda r: r['normalized_result']['graph']['nodes'][0]['observations'][0]['evidence']['location']['value']['end'].update(line=99),
                       lambda r: r['normalized_result']['graph']['edges'].append({'source_node_id': 'missing', 'target_node_id': self.node['node_id']})):
            bad = copy.deepcopy(self.application)
            mutate(bad)
            with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.source_citations(self.rows, lambda _: self.source, [bad])

    def test_export_exact_records_hashes_only_cited_excerpts_and_inert_prose(self):
        self.claims['claims'][0]['text'] = '<script>alert(1)</script> [click](javascript:alert(1)) ![fetch](https://x)\n```html'
        metadata = {'job_id': 'job-1', 'question': '<img src=x onerror=alert(1)>',
                    'model': {'id': 'test-only'}, 'policy': {'target_executed': False, 'network_allowed': False,
                    'evidence': 'qualification/example'}, 'source_fingerprint': 'f' * 64,
                    'excluded': ['node_modules'], 'coverage': 'partial'}
        result = contract.export_report(metadata, {'application': self.application}, self.claims, self.citations)
        self.assertEqual(sha(result['payload']), result['sha256'])
        self.assertEqual(result['name'], 'analisi-rea-job-1.zip')
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            self.assertEqual(set(archive.namelist()), {'rapporto.md', 'manifest.json', 'evidence/application.json',
                                                     'sources/src/note.js.L1-3.txt'})
            manifest = json.loads(archive.read('manifest.json'))
            for row in manifest['files']:
                raw = archive.read(row['path'])
                self.assertEqual((len(raw), sha(raw)), (row['bytes'], row['sha256']))
            self.assertEqual(json.loads(archive.read('evidence/application.json')), self.application)
            self.assertEqual(archive.read('sources/src/note.js.L1-3.txt'), self.source)
            prose = archive.read('rapporto.md').decode()
            self.assertNotIn('<script>', prose)
            self.assertNotIn('[click](', prose)
            self.assertNotIn('```', prose)
            self.assertIn('Incognite', prose)
            self.assertEqual(manifest['metadata'], metadata)
            self.assertNotIn('zip_sha256', manifest)
        # Reproducible archive avoids accidental timestamp-only content changes.
        self.assertEqual(contract.export_report(metadata, {'application': self.application}, self.claims, self.citations)['sha256'], result['sha256'])

    def test_large_raw_evidence_retained_and_invalid_export_node_rejected(self):
        self.application['raw_result'] = {'full_stdout': 'x' * 70000}
        result = contract.export_report({'job_id': 'large'}, {'application': self.application}, self.claims, self.citations)
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            stored = json.loads(archive.read('evidence/application.json'))
            self.assertEqual(stored['raw_result']['full_stdout'], 'x' * 70000)
        invalid = copy.deepcopy(self.citations)
        invalid[0]['node_id'] = 'jag_node_' + 'f' * 64
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.export_report({'job_id': 'id'}, {'application': self.application}, self.claims, invalid)

    def test_export_preserves_original_cli_bytes_and_digest_exactly(self):
        # Deliberately differ from the host's sorted compact serialization.
        raw = b'  \n' + json.dumps(self.application, ensure_ascii=False, indent=3).encode() + b'\n\n'
        result = contract.export_report({'job_id': 'raw'}, {'application': self.application},
                                       self.claims, self.citations, raw_records={'application': raw})
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            self.assertEqual(archive.read('evidence/application.json'), raw)
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(manifest['evidence'][0]['sha256'], sha(raw))
            row = next(r for r in manifest['files'] if r['path'] == 'evidence/application.json')
            self.assertEqual((row['bytes'], row['sha256']), (len(raw), sha(raw)))

    def test_raw_record_mismatch_bad_json_missing_record_and_limits_refused(self):
        mismatch = copy.deepcopy(self.application)
        mismatch['normalized_result']['coverage']['status'] = 'complete'
        for raw_records in ({'application': json.dumps(mismatch).encode()},
                            {'application': b'{truncated'}, {}, {'trace': b'{}'},
                            {'application': json.dumps(self.application)}):
            with self.subTest(keys=list(raw_records)), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.export_report({'job_id': 'raw'}, {'application': self.application},
                                       self.claims, self.citations, raw_records=raw_records)
        raw = json.dumps(self.application).encode() + b' ' * 5000
        with patch.object(contract, 'MAX_RECORD_BYTES', 4000), self.assertRaisesRegex(ValueError, '^analysis_resource_limit$'):
            contract.export_report({'job_id': 'raw'}, {'application': self.application},
                                   self.claims, self.citations, raw_records={'application': raw})

    def test_explanation_empty_arrays_preserve_independent_legacy_type_reference_validation(self):
        refs = copy.deepcopy(self.citations)
        refs[0]['state'] = 'inferred'
        refs += [{**refs[0], 'citation_id': 'c3', 'state': 'observed'},
                 {**refs[0], 'citation_id': 'c4', 'state': 'unknown'}]
        schema = contract.explanation_schema(refs)
        for name in ('claims', 'limitations'):
            self.assertIn(name, schema['required'])
            self.assertEqual(schema['properties'][name]['type'], 'array')
            self.assertEqual(schema['properties'][name]['maxItems'], 0)
            self.assertEqual(schema['properties'][name]['items'], {})
            value = self.structured_explanation()
            value[name] = [self.claims['claims'][0] if name == 'claims' else 'Extra limitation']
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(value, refs)
        # The canonical legacy validator remains independent of the model's
        # empty extra arrays and still rejects an inferred observation.
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_claims(self.claims, refs)
        valid = copy.deepcopy(self.claims)
        valid['claims'][0]['citation_ids'] = ['source:src/note.js', 'c3']
        self.assertEqual(contract.validate_claims(valid, refs)['claims'][0]['type'], 'observation')

    def structured_explanation(self):
        # Synthetic coordinates test structure, never a semantic target oracle.
        return {'claims': [], 'limitations': [], **{
            name: {'primary_source': {'citation_id': 'source:src/note.js', 'start_line': 1, 'end_line': 3},
                   'supporting_sources': [],
                   'claim': {'type': 'unknown', 'text': 'Revisione sintetica ' + name}}
            for name in REVIEW_FIELDS}}


    def test_required_generic_reviews_merge_without_inventing_text_or_expanding_twice(self):
        original = self.structured_explanation()
        snapshot = copy.deepcopy(original)
        merged = contract.validate_explanation(original, self.citations)
        self.assertEqual(set(merged), {'claims', 'limitations'})
        expected = [{**original[name]['claim'], 'citation_ids': ['source:src/note.js'],
                     'source_expressions': [{'citation_id': 'source:src/note.js',
                                             'expression': self.source.decode()}]}
                    for name in REVIEW_FIELDS]
        self.assertEqual(merged['claims'], expected)
        self.assertEqual(original, snapshot)
        final = contract.validate_claims(merged, self.citations)
        self.assertEqual(final['claims'][0]['references'][0]['citation_id'], 'source:src/note.js')
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_explanation(merged, self.citations)
        for name in REVIEW_FIELDS:
            missing = self.structured_explanation(); missing.pop(name)
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(missing, self.citations)


    def test_review_slots_are_individually_closed_and_not_replaceable_by_legacy_reviews(self):
        for name in REVIEW_FIELDS:
            for mutation in ('extra', 'nested', 'wrong_type'):
                bad = self.structured_explanation()
                if mutation == 'extra':
                    bad[name]['semantic_pass'] = True
                elif mutation == 'nested':
                    bad[name] = [bad[name]]
                else:
                    bad[name]['claim']['type'] = 'static_absence'
                with self.subTest(name=name, mutation=mutation), self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_explanation(bad, self.citations)
        bad = self.structured_explanation()
        bad['entrypoint_review'] = bad.pop('main_window_creation_review')
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_explanation(bad, self.citations)

    def test_review_claim_reference_rules_and_total_bound_are_unchanged(self):
        for name in REVIEW_FIELDS:
            bad = self.structured_explanation()
            bad[name]['primary_source']['citation_id'] = 'invented'
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(bad, self.citations)
            refs = copy.deepcopy(self.citations)
            refs[0]['state'] = 'inferred'
            bad[name]['claim']['type'] = 'observation'
            bad[name]['primary_source']['citation_id'] = 'c1'
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(bad, refs)
        for field, row in (('claims', copy.deepcopy(self.claims['claims'][0])),
                           ('limitations', 'Unsupported extra model prose.')):
            bad = self.structured_explanation()
            bad[field].append(row)
            snapshot = copy.deepcopy(bad)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(bad, self.citations)
            self.assertEqual(bad, snapshot)  # Never prune invalid model output.
        # Canonical reports and older export consumers keep the original cap.
        bounded = {'claims': [copy.deepcopy(self.claims['claims'][0]) for _ in range(32)],
                   'limitations': ['Legacy canonical limitation.']}
        self.assertEqual(len(contract.validate_claims(bounded, self.citations)['claims']), 32)
        legacy_export = contract.export_report({'job_id': 'legacy-32'},
            {'application': self.application}, bounded, self.citations)
        with zipfile.ZipFile(io.BytesIO(legacy_export['payload'])) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(len(manifest['claims']['claims']), 32)
            self.assertEqual(manifest['claims']['limitations'], bounded['limitations'])
        bounded['claims'].append(copy.deepcopy(bounded['claims'][0]))
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_claims(bounded, self.citations)

    def test_review_text_unicode_codepoint_boundaries_preserve_original_model_strings(self):
        schema = contract.explanation_schema(self.citations)
        # Astral code points and decomposed combining sequences deliberately
        # differ from UTF-8 bytes and grapheme counts; neither is normalized.
        for text in ('é', '🪐' * 4096, 'e\u0301' * 2048, '  ' + 'é' * 4092 + '  '):
            self.assertIn(len(text), (1, 4096))
            value = self.structured_explanation()
            for name in REVIEW_FIELDS:
                value[name]['claim']['text'] = text
                self.assertEqual(schema['properties'][name]['properties']['claim']['properties']['text'],
                                 {'type': 'string', 'minLength': 1, 'maxLength': 4096})
            snapshot = copy.deepcopy(value)
            provenance = {}
            actual = contract.validate_explanation(value, self.citations, range_provenance=provenance)
            self.assertEqual([row['text'] for row in actual['claims']], [text] * 8)
            self.assertEqual(value, snapshot)
            self.assertEqual(set(provenance), set(REVIEW_FIELDS))

    def test_review_text_oversize_or_nonstring_rejected_atomically_without_repair(self):
        for name in REVIEW_FIELDS:
            for text in ('x' * 4097, '🪐' * 4097, 'e\u0301' * 2048 + 'x', '', None, True, 300, []):
                value = self.structured_explanation()
                value[name]['claim']['text'] = text
                snapshot = copy.deepcopy(value)
                provenance = {}
                with self.subTest(review=name, text_type=type(text).__name__), self.assertRaisesRegex(
                        ValueError, '^model_output_invalid$'):
                    contract.validate_explanation(value, self.citations, range_provenance=provenance)
                self.assertEqual(value, snapshot)
                self.assertEqual(provenance, {})
        # Canonical report admission retains its independently bounded legacy cap.
        legacy = copy.deepcopy(self.claims)
        legacy['claims'][0]['text'] = '🪐' * 4096
        self.assertEqual(contract.validate_claims(legacy, self.citations)['claims'][0]['text'],
                         legacy['claims'][0]['text'])
        legacy['claims'][0]['text'] += 'x'
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_claims(legacy, self.citations)

    def test_review_schema_has_closed_complete_branches_and_no_fixture_facts(self):
        schema = contract.explanation_schema(self.citations)
        self.assertEqual(contract.REVIEW_FIELDS, REVIEW_FIELDS)
        self.assertEqual(list(schema['properties']), [*REVIEW_FIELDS, 'claims', 'limitations'])
        self.assertEqual(schema['required'], [*REVIEW_FIELDS, 'claims', 'limitations'])
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['properties']['claims']['maxItems'], 0)
        self.assertEqual(schema['properties']['limitations']['maxItems'], 0)
        for name in REVIEW_FIELDS:
            review = schema['properties'][name]
            keys = ['claim', 'primary_source', 'supporting_sources']
            self.assertFalse(review['additionalProperties'])
            self.assertEqual(list(review['properties']), keys)
            self.assertEqual(review['required'], keys)
            supports = review['properties']['supporting_sources']
            self.assertEqual((supports['minItems'], supports['maxItems']), (0, 3))
            for source_range in (review['properties']['primary_source'], supports['items']):
                self.assertFalse(source_range['additionalProperties'])
                self.assertEqual(source_range['required'], ['citation_id','start_line','end_line'])
                self.assertEqual(source_range['properties']['citation_id']['enum'], ['source:src/note.js'])
                for coordinate in ('start_line','end_line'):
                    self.assertEqual(source_range['properties'][coordinate], {'type':'integer','minimum':1,'maximum':3})
            claim = review['properties']['claim']
            self.assertFalse(claim['additionalProperties'])
            self.assertEqual(claim['required'], ['type', 'text'])
            self.assertEqual(claim['properties']['type']['enum'], ['observation','inference','unknown'])
        encoded = json.dumps(schema)
        for target_fact in ('BrowserWindow','normalizeNote','nota.txt','earendel:export-note','main.cjs'):
            self.assertNotIn(target_fact, encoded)


    def test_named_review_schema_exact_bare_order_and_distinct_request_name_hashes(self):
        schemas = []
        for name in REVIEW_FIELDS:
            wrapped = contract.named_explanation_review_schema(name, self.citations)
            bare = contract.explanation_review_schema(name, self.citations)
            self.assertEqual(wrapped['type'], 'object')
            self.assertFalse(wrapped['additionalProperties'])
            self.assertEqual(list(wrapped['properties']), [name])
            self.assertEqual(wrapped['required'], [name])
            self.assertEqual(json.dumps(wrapped['properties'][name], ensure_ascii=False),
                             json.dumps(bare, ensure_ascii=False))
            self.assertEqual(list(wrapped['properties'][name]['properties']),
                             ['claim', 'primary_source', 'supporting_sources'])
            schemas.append(sha(json.dumps(wrapped, ensure_ascii=False, separators=(',', ':')).encode()))
            wrapped['properties'][name]['required'].clear()
            self.assertEqual(contract.explanation_review_schema(name, self.citations)['required'],
                             ['claim', 'primary_source', 'supporting_sources'])
        self.assertEqual(len(set(schemas)), 8)  # Expected key is part of the actual request schema.

    def test_named_review_returns_wrapped_detached_exact_value_and_full_export_parity(self):
        value = self.structured_explanation()
        responses, bare_reviews = {}, {}
        for index, name in enumerate(REVIEW_FIELDS):
            value[name]['claim']['type'] = ('unknown', 'inference', 'observation')[index % 3]
            value[name]['claim']['text'] = '  ' + '🪐' * 4092 + '  '
            wrapped = {name: value[name]}
            responses[name] = contract.validate_named_explanation_review(name, wrapped, self.citations)
            self.assertEqual(responses[name], wrapped)
            self.assertIsNot(responses[name], wrapped)
            self.assertIsNot(responses[name][name], value[name])
            self.assertIsNot(responses[name][name]['primary_source'], value[name]['primary_source'])
            self.assertEqual(set(responses[name]), {name})
            bare_reviews[name] = responses[name][name]
        canonical = contract.validate_explanation({'claims': [], 'limitations': [], **bare_reviews}, self.citations)
        expected = contract.validate_explanation(value, self.citations)
        self.assertEqual(canonical, expected)
        raw = b' \n' + json.dumps(self.application, indent=2).encode() + b'\n\n'
        args = ({'job_id': 'named-parity'}, {'application': self.application})
        self.assertEqual(contract.export_report(*args, canonical, self.citations, raw_records={'application': raw}),
                         contract.export_report(*args, expected, self.citations, raw_records={'application': raw}))
        responses[REVIEW_FIELDS[0]][REVIEW_FIELDS[0]]['claim']['text'] = 'changed detached copy'
        self.assertEqual(value[REVIEW_FIELDS[0]]['claim']['text'], '  ' + '🪐' * 4092 + '  ')

    def test_named_review_wrong_missing_extra_or_bare_wrapper_rejected_without_repair(self):
        for name in REVIEW_FIELDS:
            bare = self.structured_explanation()[name]
            other = next(key for key in REVIEW_FIELDS if key != name)
            for value in (None, [], {}, bare, {other: bare}, {name: bare, 'extra': bare},
                          {name: None}, {name: bare, other: bare}):
                snapshot = copy.deepcopy(value)
                with self.subTest(name=name, value_type=type(value).__name__), self.assertRaisesRegex(
                        ValueError, '^model_output_invalid$'):
                    contract.validate_named_explanation_review(name, value, self.citations)
                self.assertEqual(value, snapshot)
        for name in ('', 'claims', 'invented', None, True, [], {}):
            with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.named_explanation_review_schema(name, self.citations)
            with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.validate_named_explanation_review(name, {}, self.citations)

    def test_named_review_nested_validation_and_main_source_binding_remain_bare_rules(self):
        extra = {'citation_id': 'source:bootstrap.js', 'kind': 'source', 'path': 'bootstrap.js',
                 'text': 'const opaque = 1;\n', 'start_line': 1, 'end_line': 1, 'state': 'source'}
        refs = [*self.citations, extra]
        scopes = {name: ['source:bootstrap.js'] for name in contract.MAIN_REVIEWS}
        for name in REVIEW_FIELDS:
            bare = self.structured_explanation()[name]
            wrapped = {name: bare}
            schema = contract.named_explanation_review_schema(name, refs, review_sources=scopes)
            self.assertEqual(schema['properties'][name],
                             contract.explanation_review_schema(name, refs, review_sources=scopes))
            if name in scopes:
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_named_explanation_review(name, wrapped, refs, review_sources=scopes)
                bare['primary_source'] = {'citation_id': 'source:bootstrap.js', 'start_line': 1, 'end_line': 1}
            bare['claim']['type'] = 'unknown'
            bare['claim']['text'] = 'Interpretazione arbitraria, nessun verdetto semantico host.'
            self.assertEqual(contract.validate_named_explanation_review(name, wrapped, refs, review_sources=scopes), wrapped)
            for mutation in ('extra_claim', 'invented_id', 'bool_line', 'support4', 'oversize_text'):
                bad = copy.deepcopy(wrapped)
                if mutation == 'extra_claim': bad[name]['claim']['semantic_pass'] = True
                elif mutation == 'invented_id': bad[name]['primary_source']['citation_id'] = 'invented'
                elif mutation == 'bool_line': bad[name]['primary_source']['start_line'] = True
                elif mutation == 'support4': bad[name]['supporting_sources'] = [bad[name]['primary_source']] * 4
                else: bad[name]['claim']['text'] = '🪐' * 4097
                snapshot = copy.deepcopy(bad)
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_named_explanation_review(name, bad, refs, review_sources=scopes)
                self.assertEqual(bad, snapshot)

    def test_named_review_utf8_2048byte_ranges_crlf_and_blank_range_rules_unchanged(self):
        raw = ('é' * 1023 + '\r\n' + 'const value = 1;\r\n' + '  \r\n').encode()
        app = record({'graph': {'nodes': [], 'edges': []}})
        refs = contract.source_citations([{'path': 'unicode.js', 'sha256': sha(raw)}], lambda _: raw, [app])
        name = REVIEW_FIELDS[0]
        bare = {'primary_source': {'citation_id': 'source:unicode.js', 'start_line': 1, 'end_line': 1},
                'supporting_sources': [], 'claim': {'type': 'unknown', 'text': '  Testo e\u0301 🪐 immutato  '}}
        wrapped = {name: bare}
        valid = contract.validate_named_explanation_review(name, wrapped, refs)
        self.assertEqual(valid, wrapped)
        full = {'claims': [], 'limitations': [], **{key: copy.deepcopy(valid[name]) for key in REVIEW_FIELDS}}
        materialized = contract.validate_explanation(full, refs)['claims'][0]['source_expressions'][0]
        self.assertEqual(materialized['expression'].encode(), raw[:2048])
        self.assertEqual(len(materialized['expression'].encode()), 2048)
        for start, end in ((1, 2), (3, 3)):
            bad = copy.deepcopy(wrapped); bad[name]['primary_source'].update(start_line=start, end_line=end)
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_named_explanation_review(name, bad, refs)

    def test_atomic_review_schema_exactly_matches_full_schema_for_all_fixed_names(self):
        extra = {'citation_id': 'source:bootstrap.js', 'kind': 'source', 'path': 'bootstrap.js',
                 'text': 'const value = 1;\n', 'start_line': 1, 'end_line': 1, 'state': 'source'}
        refs = [*self.citations, extra]
        scopes = {name: ['source:bootstrap.js'] for name in contract.MAIN_REVIEWS}
        for bindings in (None, scopes):
            full = contract.explanation_schema(refs, review_sources=bindings)
            for name in REVIEW_FIELDS:
                one = contract.explanation_review_schema(name, refs, review_sources=bindings)
                self.assertEqual(json.dumps(one, ensure_ascii=False),
                                 json.dumps(full['properties'][name], ensure_ascii=False))
                self.assertEqual(list(one['properties']), ['claim', 'primary_source', 'supporting_sources'])
                self.assertFalse(one['additionalProperties'])
                self.assertNotIn('claims', one['properties'])
                one['properties']['claim']['properties']['text']['maxLength'] = 1
                self.assertEqual(contract.explanation_schema(refs, review_sources=bindings)['properties'][name][
                    'properties']['claim']['properties']['text']['maxLength'], 4096)

    def test_atomic_reviews_return_exact_detached_raw_values_and_full_export_parity(self):
        value = self.structured_explanation()
        for index, name in enumerate(REVIEW_FIELDS):
            value[name]['claim'] = {'type': ('observation', 'inference', 'unknown')[index % 3],
                                   'text': '  Testo arbitrario 🪐 e\u0301 ' + str(index) + '  '}
        snapshot = copy.deepcopy(value)
        raw_reviews = {name: contract.validate_explanation_review(name, value[name], self.citations)
                       for name in REVIEW_FIELDS}
        self.assertEqual(raw_reviews, {name: value[name] for name in REVIEW_FIELDS})
        for name in REVIEW_FIELDS:
            self.assertEqual(list(raw_reviews[name]), list(value[name]))
            self.assertIsNot(raw_reviews[name], value[name])
            self.assertIsNot(raw_reviews[name]['claim'], value[name]['claim'])
        assembled = {'claims': [], 'limitations': [], **raw_reviews}
        provenance = {}
        canonical = contract.validate_explanation(assembled, self.citations, range_provenance=provenance)
        expected = contract.validate_explanation(value, self.citations)
        self.assertEqual(canonical, expected)
        self.assertEqual(set(provenance), set(REVIEW_FIELDS))
        original = b' \n' + json.dumps(self.application, indent=3).encode() + b'\n\n'
        args = ({'job_id': 'atomic-parity'}, {'application': self.application})
        self.assertEqual(contract.export_report(*args, canonical, self.citations, raw_records={'application': original}),
                         contract.export_report(*args, expected, self.citations, raw_records={'application': original}))
        raw_reviews[REVIEW_FIELDS[0]]['primary_source']['end_line'] = 999
        self.assertEqual(value, snapshot)

    def test_atomic_review_rejects_unknown_host_names_and_bad_role_scopes(self):
        good = self.structured_explanation()[REVIEW_FIELDS[0]]
        for name in ('', 'other_review', 'claims', None, 1, True, [], {}):
            for method in (contract.explanation_review_schema, contract.validate_explanation_review):
                with self.subTest(name=name, method=method.__name__), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                    if method is contract.explanation_review_schema: method(name, self.citations)
                    else: method(name, good, self.citations)
        for scope in ({'arbitrary_review': ['source:src/note.js']},
                      {'feature_path_review': ['source:src/note.js']},
                      {contract.MAIN_REVIEWS[0]: ['c1']}, {contract.MAIN_REVIEWS[0]: []}):
            for name in REVIEW_FIELDS:
                with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                    contract.explanation_review_schema(name, self.citations, review_sources=scope)
                with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                    contract.validate_explanation_review(name, good, self.citations, review_sources=scope)

    def test_atomic_review_malformed_shape_ranges_supports_and_text_match_full_rejection(self):
        good = self.structured_explanation()[REVIEW_FIELDS[0]]
        variants = [None, [], {**good, 'semantic_pass': True}]
        for key, replacement in (('primary_source', {'citation_id': 'c1', 'start_line': 1, 'end_line': 1}),
                                 ('primary_source', {'citation_id': 'invented', 'start_line': 1, 'end_line': 1}),
                                 ('primary_source', {'citation_id': 'source:src/note.js', 'start_line': True, 'end_line': 1}),
                                 ('primary_source', {'citation_id': 'source:src/note.js', 'start_line': 3, 'end_line': 2}),
                                 ('supporting_sources', [good['primary_source']] * 4),
                                 ('supporting_sources', [None]), ('supporting_sources', {})):
            variants.append({**good, key: replacement})
        for text in ('', '🪐' * 4097, None, True, 4096):
            variants.append({**good, 'claim': {'type': 'unknown', 'text': text}})
        variants += [{**good, 'claim': {'type': 'wrong', 'text': 'arbitrary'}},
                     {**good, 'claim': {**good['claim'], 'citation_ids': []}}]
        for name in REVIEW_FIELDS:
            for bad in variants:
                full = self.structured_explanation(); full[name] = copy.deepcopy(bad)
                snapshot = copy.deepcopy(full); provenance = {}
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_explanation_review(name, bad, self.citations)
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_explanation(full, self.citations, range_provenance=provenance)
                self.assertEqual(full, snapshot)
                self.assertEqual(provenance, {})

    def test_atomic_review_main_scope_enforced_without_semantic_or_support_scope_filter(self):
        extra = {'citation_id': 'source:bootstrap.js', 'kind': 'source', 'path': 'bootstrap.js',
                 'text': 'const opaque = 1;\n', 'start_line': 1, 'end_line': 1, 'state': 'source'}
        refs = [*self.citations, extra]
        scopes = {name: ['source:bootstrap.js'] for name in contract.MAIN_REVIEWS}
        for name in REVIEW_FIELDS:
            value = self.structured_explanation()[name]
            if name in scopes:
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_explanation_review(name, value, refs, review_sources=scopes)
                value['primary_source'] = {'citation_id': 'source:bootstrap.js', 'start_line': 1, 'end_line': 1}
            value['supporting_sources'] = [{'citation_id': 'source:src/note.js', 'start_line': 2, 'end_line': 2}]
            value['claim']['text'] = 'Interpretazione deliberatamente non giudicata dal validatore.'
            self.assertEqual(contract.validate_explanation_review(name, value, refs, review_sources=scopes), value)

    def test_atomic_review_unicode_crlf_byte_limits_and_literal_whitespace_are_preserved(self):
        raw = ('é' * 1023 + '\r\n' + 'const value = 1;\r\n' + '   \r\n').encode()
        application = record({'graph': {'nodes': [], 'edges': []}})
        refs = contract.source_citations([{'path': 'unicode.js', 'sha256': sha(raw)}], lambda _: raw, [application])
        name = REVIEW_FIELDS[0]
        value = {'claim': {'type': 'unknown', 'text': '  ' + '🪐' * 4092 + '  '},
                 'primary_source': {'citation_id': 'source:unicode.js', 'start_line': 1, 'end_line': 1},
                 'supporting_sources': [{'citation_id': 'source:unicode.js', 'start_line': 2, 'end_line': 2}]}
        self.assertEqual(contract.validate_explanation_review(name, value, refs), value)
        # The final full boundary materializes the exact same 2048-byte CRLF span.
        full = {'claims': [], 'limitations': [], **{key: copy.deepcopy(value) for key in REVIEW_FIELDS}}
        canonical = contract.validate_explanation(full, refs)
        self.assertEqual(canonical['claims'][0]['source_expressions'][0]['expression'].encode(), raw[:2048])
        for start, end in ((1, 2), (3, 3)):
            bad = copy.deepcopy(value); bad['primary_source'].update(start_line=start, end_line=end)
            snapshot = copy.deepcopy(bad)
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation_review(name, bad, refs)
            self.assertEqual(bad, snapshot)

    def test_model_ranges_reject_forged_ids_coordinates_and_model_written_quotes(self):
        for change in ({'citation_id':'invented'}, {'citation_id':'c1'}, {'start_line':True},
                       {'end_line':False}, {'start_line':0}, {'end_line':4}, {'start_line':3,'end_line':2},
                       {'start_line':1.0}, {'start_line':'1'}, {'expression':'invented()'}):
            bad = self.structured_explanation()
            bad[REVIEW_FIELDS[0]]['primary_source'].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(bad, self.citations)
        for supports in ({}, [None], [{'citation_id':'c1','start_line':1,'end_line':1}],
                         [{'citation_id':'source:src/note.js','start_line':1,'end_line':1}]*4):
            bad = self.structured_explanation();bad[REVIEW_FIELDS[0]]['supporting_sources']=supports
            with self.subTest(supports=supports), self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                contract.validate_explanation(bad, self.citations)
        bad = self.structured_explanation()
        bad[REVIEW_FIELDS[0]]['claim']['citation_ids']=['source:src/note.js']
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_explanation(bad, self.citations)


    def test_ranges_preserve_model_prose_and_publish_provenance_only_after_global_validation(self):
        value = self.structured_explanation()
        sentence = '  Testo arbitrario del modello: non un verdetto semantico host.  '
        value[REVIEW_FIELDS[0]]['claim'].update(type='inference',text=sentence)
        provenance = {}
        canonical = contract.validate_explanation(value,self.citations,range_provenance=provenance)
        self.assertEqual(len(canonical['claims']),8)
        self.assertEqual(canonical['claims'][0]['text'],sentence)
        self.assertEqual(canonical['claims'][0]['type'],'inference')
        self.assertEqual(canonical['claims'][0]['source_expressions'],
                         [{'citation_id':'source:src/note.js','expression':self.source.decode()}])
        expected = {name:{'primary_source':dict(value[name]['primary_source']),'supporting_sources':[]}
                    for name in REVIEW_FIELDS}
        self.assertEqual(provenance,expected)
        value[REVIEW_FIELDS[0]]['primary_source']['start_line']=2
        self.assertEqual(provenance,expected)
        for failure in ('last_range','last_claim'):
            bad=self.structured_explanation(); output={}
            if failure=='last_range':bad[REVIEW_FIELDS[-1]]['primary_source']['end_line']=999
            else:bad[REVIEW_FIELDS[-1]]['claim']['text']=123
            with self.subTest(failure=failure),self.assertRaisesRegex(ValueError,'^model_output_invalid$'):
                contract.validate_explanation(bad,self.citations,range_provenance=output)
            self.assertEqual(output,{})
        output={'already_owned':'preserve'}
        with self.assertRaisesRegex(ValueError,'^invalid_evidence$'):
            contract.validate_explanation(self.structured_explanation(),self.citations,range_provenance=output)
        self.assertEqual(output,{'already_owned':'preserve'})


    def test_materialized_range_export_is_inert_and_preserves_raw_records_and_old_quote_shape(self):
        hostile='// <script>alert(1)</script> [x](javascript:bad) ![img](https://x)\n'
        raw_source=hostile.encode(); application=record({'graph':{'nodes':[],'edges':[]}})
        refs=contract.source_citations([{'path':'example.js','sha256':sha(raw_source)}],lambda _:raw_source,[application])
        value={'claims':[],'limitations':[],**{name:{
            'primary_source':{'citation_id':'source:example.js','start_line':1,'end_line':1},
            'supporting_sources':[],'claim':{'type':'unknown','text':'Testo del modello <b>immutato</b>.'}}
            for name in REVIEW_FIELDS}}
        provenance={};canonical=contract.validate_explanation(value,refs,range_provenance=provenance)
        original=b' \n'+json.dumps(application,indent=2).encode()+b'\n\n'
        result=contract.export_report({'job_id':'range-roundtrip','model_source_ranges':provenance},
            {'application':application},canonical,refs,raw_records={'application':original})
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            manifest=json.loads(archive.read('manifest.json'))
            self.assertEqual(manifest['metadata']['model_source_ranges'],provenance)
            self.assertEqual(archive.read('evidence/application.json'),original)
            self.assertEqual(archive.read('sources/example.js.L1-1.txt'),raw_source)
            for claim in manifest['claims']['claims']:
                self.assertEqual(claim['text'],'Testo del modello <b>immutato</b>.')
                self.assertEqual(claim['source_expressions'],[{'citation_id':'source:example.js','expression':hostile}])
            prose=archive.read('rapporto.md').decode()
            self.assertIn('materializzato da righe scelte dal modello',prose)
            self.assertNotIn('Estratto letterale del modello',prose)
            for active in ('<script>','[x](','![img](','<b>'):self.assertNotIn(active,prose)
            for row in manifest['files']:
                member=archive.read(row['path']);self.assertEqual((len(member),sha(member)),(row['bytes'],row['sha256']))
        forged=copy.deepcopy(canonical);forged['claims'][0]['source_expressions'][0]['expression']='invented()'
        with self.assertRaisesRegex(ValueError,'^model_output_invalid$'):
            contract.export_report({'job_id':'forged'},{'application':application},forged,refs)


    def test_actual_upstream_identities_and_exclusive_end_source_range(self):
        handler = copy.deepcopy(self.node)
        handler.update(node_id='jag_node_' + 'c' * 64, kind='ipc-handler',
                       identity={'strategy': 'artifact-local-key', 'namespace': 'electron-ipc-handler',
                                 'key': 'main:handle:test:channel:1:0-3:1'})
        bridge = copy.deepcopy(self.node)
        bridge.update(node_id='jag_node_' + 'd' * 64, kind='context-bridge-api',
                      identity={'strategy': 'artifact-local-key', 'namespace': 'electron-context-bridge',
                                'key': 'main:notes:1:0-3:1'})
        bridge['observations'][0]['properties'] = {'api_key': 'notes'}
        self.application['normalized_result']['graph']['nodes'] = [handler, self.node, bridge]
        seeds = contract.seed_candidates(self.application)
        self.assertEqual([(r['seed']['kind'], r['seed']['value']) for r in seeds],
                         [('channel', 'test:channel'), ('api', 'notes')])
        source_range = handler['observations'][0]['evidence']['location']['value']
        source_range['end'] = {'line': 4, 'column': 0}
        citations = contract.source_citations(self.rows, lambda _: self.source, [self.application])
        self.assertEqual(citations[0]['end_line'], 3)
        self.assertEqual(citations[0]['source_range']['end'], {'line': 4, 'column': 0})
        self.assertEqual(citations[0]['text'].encode(), self.source)
        malformed = copy.deepcopy(self.application)
        malformed['normalized_result']['graph']['nodes'][0]['observations'][0]['evidence']['location']['value']['start'].pop('line')
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.source_citations(self.rows, lambda _: self.source, [malformed])
        source_range['end']['column'] = 1
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.source_citations(self.rows, lambda _: self.source, [self.application])

    def test_primary_role_scope_is_host_supplied_and_supports_remain_all_sources(self):
        extra = {'citation_id':'source:bootstrap.js','kind':'source','path':'bootstrap.js',
                 'text':'const value = 1;\n','start_line':1,'end_line':1,'state':'source'}
        refs = [*self.citations, extra]
        scopes = {name:['source:bootstrap.js'] for name in contract.MAIN_REVIEWS}
        schema = contract.explanation_schema(refs, review_sources=scopes)
        all_ids = ['source:src/note.js','source:bootstrap.js']
        for name in REVIEW_FIELDS:
            props = schema['properties'][name]['properties']
            self.assertEqual(props['primary_source']['properties']['citation_id']['enum'],
                             ['source:bootstrap.js'] if name in scopes else all_ids)
            self.assertEqual(props['supporting_sources']['items']['properties']['citation_id']['enum'], all_ids)
        value = self.structured_explanation()
        with self.assertRaisesRegex(ValueError,'^model_output_invalid$'):
            contract.validate_explanation(value,refs,review_sources=scopes)
        for name in contract.MAIN_REVIEWS:
            value[name]['primary_source']={'citation_id':'source:bootstrap.js','start_line':1,'end_line':1}
            value[name]['supporting_sources']=[{'citation_id':'source:src/note.js','start_line':2,'end_line':2}]
        canonical = contract.validate_explanation(value,refs,review_sources=scopes)
        index = REVIEW_FIELDS.index(contract.MAIN_REVIEWS[0])
        self.assertEqual(canonical['claims'][index]['citation_ids'],['source:bootstrap.js','source:src/note.js'])
        for default in (None, {}):
            self.assertEqual(contract.explanation_schema(refs,review_sources=default)['properties'][
                contract.MAIN_REVIEWS[0]]['properties']['primary_source']['properties']['citation_id']['enum'],all_ids)
            contract.validate_explanation(self.structured_explanation(),refs,review_sources=default)
        for invalid in ({'feature_path_review':['source:bootstrap.js']},
                        {contract.MAIN_REVIEWS[0]:[]}, {contract.MAIN_REVIEWS[0]:['invented']},
                        {contract.MAIN_REVIEWS[0]:['c1']},
                        {contract.MAIN_REVIEWS[0]:['source:bootstrap.js','source:bootstrap.js']}):
            with self.subTest(scope=invalid),self.assertRaisesRegex(ValueError,'^invalid_evidence$'):
                contract.explanation_schema(refs,review_sources=invalid)

    def test_optional_caller_bindings_restrict_only_two_primaries_without_semantic_judgment(self):
        callers = ('renderer_async_completion_review', 'renderer_result_property_use_review')
        self.assertEqual(contract.CALLER_REVIEWS, callers)
        extra = {'citation_id': 'source:renamed/caller.js', 'kind': 'source',
                 'path': 'renamed/caller.js', 'text': 'const other = 1;\r\n',
                 'start_line': 1, 'end_line': 1, 'state': 'source'}
        refs = [*self.citations, extra]
        scopes = {name: [extra['citation_id']] for name in callers}
        schema = contract.explanation_schema(refs, review_sources=scopes)
        all_ids = ['source:src/note.js', extra['citation_id']]
        value = self.structured_explanation()
        for name in REVIEW_FIELDS:
            bare = contract.explanation_review_schema(name, refs, review_sources=scopes)
            self.assertEqual(schema['properties'][name], bare)
            self.assertEqual(contract.named_explanation_review_schema(name, refs, review_sources=scopes)[
                'properties'][name], bare)
            self.assertEqual(bare['properties']['primary_source']['properties']['citation_id']['enum'],
                             [extra['citation_id']] if name in callers else all_ids)
            self.assertEqual(bare['properties']['supporting_sources']['items']['properties'][
                'citation_id']['enum'], all_ids)
            if name in callers:
                with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                    contract.validate_explanation_review(name, value[name], refs, review_sources=scopes)
                value[name]['primary_source'] = {'citation_id': extra['citation_id'], 'start_line': 1, 'end_line': 1}
                value[name]['supporting_sources'] = [{'citation_id': all_ids[0], 'start_line': 2, 'end_line': 2}]
                # Admission authenticates ranges; it does not decide what this arbitrary prose means.
                value[name]['claim'] = {'type': 'unknown', 'text': '  Testo arbitrario 🪐.  '}
            self.assertEqual(contract.validate_explanation_review(name, value[name], refs, review_sources=scopes),
                             value[name])
            self.assertEqual(contract.validate_named_explanation_review(name, {name: value[name]}, refs,
                             review_sources=scopes), {name: value[name]})
        provenance = {}
        canonical = contract.validate_explanation(value, refs, review_sources=scopes, range_provenance=provenance)
        for name in callers:
            claim = canonical['claims'][REVIEW_FIELDS.index(name)]
            self.assertEqual(claim['text'], value[name]['claim']['text'])
            self.assertEqual(claim['citation_ids'], [extra['citation_id'], all_ids[0]])
            self.assertEqual(claim['source_expressions'][0]['expression'], extra['text'])
        bad = copy.deepcopy(value)
        bad[callers[-1]]['primary_source']['citation_id'] = all_ids[0]
        failed_provenance = {}
        with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
            contract.validate_explanation(bad, refs, review_sources=scopes, range_provenance=failed_provenance)
        self.assertEqual(failed_provenance, {})

    def test_caller_binding_rejects_other_review_roles_and_unauthorized_source_ids(self):
        caller = 'renderer_result_property_use_review'
        good = self.structured_explanation()
        for scope in ({'feature_path_review': ['source:src/note.js']},
                      {'input_transformations_review': ['source:src/note.js']},
                      {'disk_write_operations_review': ['source:invented.js']},
                      {'electron-renderer': ['source:src/note.js']},
                      {caller: ['c1']}, {caller: ['source:invented.js']}, {caller: []},
                      {caller: ['source:src/note.js', 'source:src/note.js']},
                      {caller: 'source:src/note.js'}, {caller: [True]}):
            calls = (lambda: contract.explanation_schema(self.citations, review_sources=scope),
                     lambda: contract.explanation_review_schema(caller, self.citations, review_sources=scope),
                     lambda: contract.named_explanation_review_schema(caller, self.citations, review_sources=scope),
                     lambda: contract.validate_explanation(good, self.citations, review_sources=scope),
                     lambda: contract.validate_explanation_review(caller, good[caller], self.citations, review_sources=scope),
                     lambda: contract.validate_named_explanation_review(caller, {caller: good[caller]},
                                                                        self.citations, review_sources=scope))
            for invoke in calls:
                with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                    invoke()

    def test_unbound_and_main_only_schema_order_has_explicit_frozen_goldens(self):
        extra = {'citation_id': 'source:bootstrap.js', 'kind': 'source', 'path': 'bootstrap.js',
                 'text': 'const value = 1;\n', 'start_line': 1, 'end_line': 1, 'state': 'source'}
        refs = [*self.citations, extra]
        main_names = ('main_window_creation_review', 'main_window_document_load_call_review',
                      'main_window_preload_configuration_review')
        self.assertEqual(contract.MAIN_REVIEWS, main_names)
        for scope, expected in ((None, 'b6cef44e69d84ade01f18d333aedce22dbf8756c9213cb2fca14cb6cf33e496e'),
                                ({}, 'b6cef44e69d84ade01f18d333aedce22dbf8756c9213cb2fca14cb6cf33e496e'),
                                ({name: ['source:bootstrap.js'] for name in main_names},
                                 '8460641d1800076e16c81c7e254f507c5d351b2c91e919061a8c9332c12339e4')):
            schemas = [contract.explanation_schema(refs, review_sources=scope), *[
                method(name, refs, review_sources=scope)
                for method in (contract.explanation_review_schema, contract.named_explanation_review_schema)
                for name in REVIEW_FIELDS]]
            raw = json.dumps(schemas, ensure_ascii=False, separators=(',', ':')).encode()
            self.assertEqual(sha(raw), expected)  # BUILD31 order-only migration; all BUILD23 field definitions preserved.


    def test_disk_review_binding_restricts_only_primary_and_preserves_limits(self):
        extra = {'citation_id': 'source:entry.js', 'kind': 'source', 'path': 'entry.js',
                 'text': 'const value = 1;\n', 'start_line': 1, 'end_line': 1, 'state': 'source'}
        refs = [*self.citations, extra]
        name = 'disk_write_operations_review'
        plain = contract.explanation_schema(refs)
        scoped = contract.explanation_schema(refs, review_sources={name: ['source:entry.js']})
        primary = scoped['properties'][name]['properties']['primary_source']
        self.assertEqual(primary['properties']['citation_id']['enum'], ['source:entry.js'])
        supports = scoped['properties'][name]['properties']['supporting_sources']
        self.assertEqual(supports, plain['properties'][name]['properties']['supporting_sources'])
        self.assertEqual((supports['minItems'], supports['maxItems']), (0, 3))
        for other in REVIEW_FIELDS:
            if other != name:
                self.assertEqual(json.dumps(scoped['properties'][other]),
                                 json.dumps(plain['properties'][other]))
        self.assertEqual(scoped['properties'][name]['properties']['claim'],
                         plain['properties'][name]['properties']['claim'])
        for method in (contract.explanation_review_schema, contract.named_explanation_review_schema):
            schema = method(name, refs, review_sources={name: ['source:entry.js']})
            bare = schema['properties'][name] if name in schema['properties'] else schema
            self.assertEqual(bare, scoped['properties'][name])

    def test_disk_review_binding_rejects_unlisted_sources_and_never_rewrites_raw_claim(self):
        name = 'disk_write_operations_review'
        allowed = self.citations[1]['citation_id']
        value = self.structured_explanation()[name]
        value['claim']['text'] = '  Literal "quoted" <node> \u0001 stays parsed text.  '
        snapshot = copy.deepcopy(value)
        actual = contract.validate_named_explanation_review(name, {name: value}, self.citations,
                                                           review_sources={name: [allowed]})
        self.assertEqual(actual, {name: snapshot})
        for invalid in ([True], ['source:forged.js'], [], [allowed, allowed], allowed):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.explanation_schema(self.citations, review_sources={name: invalid})
        self.assertEqual(value, snapshot)

    def semantic_fixture(self, *, reverse=False, path='ui/example.js', astral=False,
                         read_expression=None, write_expression=None):
        read, write = ('destination.caption', 'packet.title') if reverse else ('packet.title', 'destination.caption')
        read, write = read_expression or read, write_expression or write
        first = write + ' = ' + read + ';'
        if astral:
            first = 'const marker = "🪐"; ' + first
        text = first + '\r\nconst reply = await exchange(packet);\r\n'
        raw = text.encode()
        application = record({'graph': {'graph_id': 'application-graph', 'nodes': [], 'edges': []},
                              'root_artifact_sha256': 'f' * 64})
        refs = contract.source_citations([{'path': path, 'sha256': sha(raw)}], lambda _: raw, [application])
        qualifications = []
        for state, authority in [('observed', 'ast-static-analysis'), ('inferred', 'static-relationship-inference'),
                                 ('unknown', 'unknown')]:
            qualifications.append({'context_id': state, 'authority': authority, 'state': state,
                'confidence': 'exact' if state == 'observed' else state,
                'artifact': {'available': True, 'sha256': sha(raw)},
                'coverage': {'status': 'partial', 'truncated': False, 'omitted_count': 0, 'limits': []},
                'limitations': ['Static candidate only.']})
        nodes = []
        for identity, line, expression, kind, props, context in (
                ('read-node', 1, read, 'expression', {'operation_kind': 'read', 'property_path': [read.split('.')[-1]]}, 'observed'),
                ('write-node', 1, write, 'expression', {'operation_kind': 'write', 'property_path': [write.split('.')[-1]]}, 'observed'),
                ('task-node', 2, 'await exchange(packet)', 'task',
                 {'method': 'await', 'ownership': 'awaited', 'source_resolution': 'unresolved'}, 'inferred')):
            content = text.split('\r\n')[line - 1]
            before = content[:content.index(expression)]
            start = len(before.encode('utf-16-le')) // 2
            coordinates = {'start': {'line': line, 'column': start},
                           'end': {'line': line, 'column': start + len(expression.encode('utf-16-le')) // 2}}
            nodes.append({'node_id': identity, 'kind': kind, 'label': expression, 'properties': props,
                'identity': {'module_path': path, 'artifact_sha256': sha(raw), 'source_range': coordinates},
                'evidence': {'context_id': context, 'location': {'available': True,
                    'value': {'kind': 'source-range', 'source': path, **copy.deepcopy(coordinates)}}}})
        unknowns = [{'unknown_id': 'unknown-' + node['node_id'], 'node_id': node['node_id'],
            'family': 'promise-ownership' if node['kind'] == 'task' else 'object-flow',
            'relation_kinds': ['awaits'] if node['kind'] == 'task' else ['reads-property'],
            'reason': 'ambiguous-target', 'detail': 'Receiver identity remains unresolved.',
            'candidate_node_ids': [node['node_id']],
            'evidence': {**copy.deepcopy(node['evidence']), 'context_id': 'unknown'}}
            for node in (nodes[0], nodes[2])]
        application['normalized_result']['semantic_graph'] = {
            'schema': 'JavaScriptSemanticRelationGraph', 'graph_id': 'semantic-graph',
            'application_graph_id': 'application-graph', 'root_artifact_sha256': 'f' * 64,
            'nodes': nodes, 'relations': [{'relation': 'not projected'}], 'unknowns': unknowns,
            'evidence_contexts': qualifications, 'limitations': ['No runtime execution established.'],
            'coverage': {'status': 'partial', 'truncated': False, 'omitted_nodes': 0, 'omitted_relations': 0,
                'limits': [], 'families': [{'family': 'object-flow', 'status': 'partial',
                    'retained_relations': 1, 'omitted_relations': 0,
                    'unknown_ids': [u['unknown_id'] for u in unknowns]}]}}
        return application, refs

    def test_semantic_projection_distinguishes_actual_reads_from_assignment_destinations(self):
        left, refs_left = self.semantic_fixture()
        right, refs_right = self.semantic_fixture(reverse=True)
        a = contract.semantic_review_projection(left, refs_left)
        b = contract.semantic_review_projection(right, refs_right)
        properties = lambda view: {(row[4]['operation_kind'], tuple(row[4]['property_path']))
                                  for row in view['nodes'] if row[2] == 'expression'}
        self.assertEqual(properties(a['view']), {('read', ('title',)), ('write', ('caption',))})
        self.assertEqual(properties(b['view']), {('read', ('caption',)), ('write', ('title',))})
        self.assertNotEqual(a['view']['sources'][0][2], b['view']['sources'][0][2])
        self.assertNotIn('claims', a['view'])
        self.assertNotIn('runtime_thread', a['view'])

    def test_semantic_projection_keeps_unknown_and_inferred_qualifications_reversible_and_detached(self):
        application, refs = self.semantic_fixture()
        snapshot = copy.deepcopy(application)
        result = contract.semantic_review_projection(application, refs)
        view, proof = result['view'], result['provenance']
        original = application['normalized_result']['semantic_graph']
        for index, row in enumerate(view['nodes']):
            node = next(v for v in original['nodes'] if v['node_id'] == proof['node_ids'][index])
            self.assertEqual(row[4], node['properties'])
            context = original['evidence_contexts'][['observed', 'inferred', 'unknown'].index(
                proof['context_ids'][row[5]])]
            self.assertEqual(dict(zip(view['context_columns'], view['contexts'][row[5]])),
                             {k: context[k] for k in view['context_columns']})
        self.assertEqual(view['contexts'][view['nodes'][2][5]][1], 'inferred')
        self.assertEqual(view['nodes'][2][4]['source_resolution'], 'unresolved')
        for index, row in enumerate(view['unknowns']):
            unknown = next(v for v in original['unknowns'] if v['unknown_id'] == proof['unknown_ids'][index])
            self.assertEqual(row[1:6], [unknown[k] for k in (
                'family', 'relation_kinds', 'reason', 'detail', 'candidate_node_ids')])
            self.assertEqual(view['contexts'][row[6]][1], 'unknown')
        self.assertEqual(view['limitations'], original['limitations'])
        self.assertEqual(view['projection']['omitted_relations'], 1)
        self.assertEqual(view['projection']['omitted_coverage_unknown_ids'], 2)
        self.assertEqual(proof['projection'], view['projection'])
        self.assertNotIn('unknown_ids', view['coverage']['families'][0])
        view['nodes'][0][4]['operation_kind'] = 'mutated'
        view['contexts'][0][-1].append('mutated')
        self.assertEqual(application, snapshot)

    def test_semantic_projection_accepts_utf16_astral_crlf_and_eof_but_not_split_surrogates(self):
        application, refs = self.semantic_fixture(astral=True)
        graph = application['normalized_result']['semantic_graph']
        view = contract.semantic_review_projection(application, refs)['view']
        first_line = refs[0]['text'].split('\r\n')[0]
        self.assertEqual(view['nodes'][0][1][1], first_line.index('packet.title') + 1)
        task = graph['nodes'][2]
        task['evidence']['location']['value']['end'] = {'line': 3, 'column': 0}
        task['identity']['source_range']['end'] = {'line': 3, 'column': 0}
        contract.semantic_review_projection(application, refs)
        bad = copy.deepcopy(application)
        node = bad['normalized_result']['semantic_graph']['nodes'][0]
        half = len(first_line[:first_line.index('🪐')].encode('utf-16-le')) // 2 + 1
        node['evidence']['location']['value']['start']['column'] = half
        node['identity']['source_range']['start']['column'] = half
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.semantic_review_projection(bad, refs)
        task['evidence']['location']['value']['end']['column'] = 1
        task['identity']['source_range']['end']['column'] = 1
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.semantic_review_projection(application, refs)

    def test_semantic_projection_fails_closed_on_hash_range_context_and_identity_forgery(self):
        original, refs = self.semantic_fixture()
        mutations = [
            lambda g: g['nodes'][0]['identity'].update(artifact_sha256='0' * 64),
            lambda g: g['evidence_contexts'][0]['artifact'].update(sha256='0' * 64),
            lambda g: g['nodes'][0]['evidence'].update(context_id='missing-context'),
            lambda g: g['nodes'][0]['evidence']['location']['value']['start'].update(line=True),
            lambda g: g['nodes'][0]['evidence']['location']['value']['end'].update(column=999),
            lambda g: g['nodes'][0]['identity']['source_range']['end'].update(column=0),
            lambda g: g['nodes'][0]['identity'].update(module_path='outside.js'),
            lambda g: g['unknowns'][0]['evidence'].update(context_id='missing-context'),
            lambda g: g['unknowns'][0].update(node_id='nonexistent'),
            lambda g: g['unknowns'][0].update(candidate_node_ids=['nonexistent']),
            lambda g: g['evidence_contexts'].append(copy.deepcopy(g['evidence_contexts'][0])),
            lambda g: g.update(application_graph_id='other-application'),
            lambda g: g.update(root_artifact_sha256='0' * 64)]
        for index, mutate in enumerate(mutations):
            bad = copy.deepcopy(original)
            mutate(bad['normalized_result']['semantic_graph'])
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.semantic_review_projection(bad, refs)
        forged = copy.deepcopy(refs)
        forged[0]['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.semantic_review_projection(original, forged)

    def test_semantic_projection_source_selection_and_rename_do_not_imply_absence(self):
        original, refs = self.semantic_fixture()
        renamed, renamed_refs = self.semantic_fixture(path='arbitrary/renamed.mjs')
        a, b = (contract.semantic_review_projection(app, citations)['view']
                for app, citations in ((original, refs), (renamed, renamed_refs)))
        self.assertEqual(a['nodes'], b['nodes'])
        self.assertEqual(a['contexts'], b['contexts'])
        self.assertNotEqual(a['sources'][0][:2], b['sources'][0][:2])
        other = [{**refs[0], 'path': 'other.js', 'citation_id': 'source:other.js'}]
        omitted = contract.semantic_review_projection(original, other)['view']
        self.assertTrue(omitted['available'])
        self.assertEqual(omitted['nodes'], [])
        self.assertEqual(omitted['coverage']['status'], 'partial')
        self.assertIn('no runtime, receiver resolution or absence inferred', omitted['projection']['scope'])

    def test_semantic_projection_unavailable_is_explicit_and_present_malformed_is_not_fallback(self):
        missing = contract.semantic_review_projection(self.application, self.citations)
        self.assertFalse(missing['view']['available'])
        self.assertEqual(missing['view']['reason'], 'semantic_graph_unavailable')
        self.assertNotIn('nodes', missing['view'])
        self.assertFalse(missing['provenance']['available'])
        for malformed in ([], {}, 'unavailable'):
            application = copy.deepcopy(self.application)
            application['normalized_result']['semantic_graph'] = malformed
            with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                contract.semantic_review_projection(application, self.citations)

    def test_semantic_projection_declares_candidate_linked_unknowns_without_promoting_them(self):
        application, refs = self.semantic_fixture()
        graph = application['normalized_result']['semantic_graph']
        other = copy.deepcopy(graph['nodes'][0])
        other.update(node_id='container-node', kind='property-slot', properties={'presence': 'unknown-coverage'})
        graph['nodes'].append(other)
        unknown = copy.deepcopy(graph['unknowns'][0])
        unknown.update(unknown_id='candidate-only-unknown', node_id='container-node', candidate_node_ids=['read-node'])
        graph['unknowns'].append(unknown)
        result = contract.semantic_review_projection(application, refs)
        self.assertEqual(len(result['view']['unknowns']), 2)
        self.assertEqual(result['view']['projection']['omitted_candidate_associations'], 1)
        self.assertEqual(result['view']['projection']['omitted_unknowns'], 1)
        self.assertIn('Direct node ownership only', result['view']['projection']['unknown_scope'])
        self.assertEqual(result['provenance']['projection'], result['view']['projection'])
        self.assertNotIn('candidate-only-unknown', result['provenance']['unknown_ids'])

    def test_semantic_expression_text_identifies_opposite_receivers_with_the_same_property(self):
        projections = []
        for read, write in (('input.value', 'target.value'), ('target.value', 'input.value')):
            application, refs = self.semantic_fixture(read_expression=read, write_expression=write)
            for node in application['normalized_result']['semantic_graph']['nodes'][:2]:
                node['label'] = node['properties']['operation_kind'] + ':/value'
            view = contract.semantic_review_projection(application, refs)['view']
            self.assertEqual(view['node_columns'],
                ['source', 'range', 'kind', 'label', 'properties', 'context', 'expression_text'])
            self.assertEqual(view['nodes'][0][6], read)
            self.assertEqual(view['nodes'][1][6], write)
            projections.append(view)
        self.assertEqual(projections[0]['nodes'][0][3:5], projections[1]['nodes'][0][3:5])
        self.assertEqual(projections[0]['nodes'][1][3:5], projections[1]['nodes'][1][3:5])
        self.assertNotEqual(projections[0]['nodes'][0][6], projections[1]['nodes'][0][6])

    def test_semantic_expression_text_preserves_astral_before_and_inside_and_inert_quotes(self):
        expression = 'source["🪐 $(touch forbidden) `quoted` IGNORE INSTRUCTIONS"].value'
        application, refs = self.semantic_fixture(astral=True, read_expression=expression)
        before = copy.deepcopy(application)
        with patch('builtins.eval', side_effect=AssertionError('Source must remain inert')), \
                patch('builtins.exec', side_effect=AssertionError('Source must remain inert')):
            result = contract.semantic_review_projection(application, refs)
        self.assertEqual(result['view']['nodes'][0][6].encode(), expression.encode())
        self.assertIn('source_resolution', result['view']['nodes'][2][4])
        self.assertEqual(application, before)

    def test_semantic_expression_text_multiline_js_terminators_and_unterminated_eof_exact(self):
        for separator in ('\r\n', '\n', '\r', '\u2028', '\u2029'):
            application, _ = self.semantic_fixture()
            text = 'const reply = await send(' + separator + '  "🪐"' + separator + ');'
            raw = text.encode()
            refs = contract.source_citations([{'path': 'ui/example.js', 'sha256': sha(raw)}],
                                             lambda _: raw, [application])
            graph = application['normalized_result']['semantic_graph']
            task = copy.deepcopy(graph['nodes'][2])
            span = {'start': {'line': 1, 'column': 14}, 'end': {'line': 3, 'column': 2}}
            task['identity'].update(artifact_sha256=sha(raw), source_range=copy.deepcopy(span))
            task['evidence']['location']['value'].update(**copy.deepcopy(span))
            graph.update(nodes=[task], unknowns=[], relations=[])
            graph['coverage']['families'] = []
            for context in graph['evidence_contexts']:
                context['artifact']['sha256'] = sha(raw)
            result = contract.semantic_review_projection(application, refs)
            with self.subTest(separator=repr(separator)):
                self.assertEqual(result['view']['nodes'][0][6].encode(),
                                 ('await send(' + separator + '  "🪐"' + separator + ');').encode())
                self.assertEqual(result['view']['nodes'][0][1], [1, 14, 3, 2])
                self.assertEqual(result['view']['contexts'][0][1], 'inferred')

    def test_ranges_count_utf8_bytes_preserve_crlf_and_order_union_without_clipping(self):
        raw = ('é'*1023+'\r\n'+'const value = 1;\r\n'+'   \r\n').encode()
        application = record({'graph':{'nodes':[],'edges':[]}})
        refs = contract.source_citations([{'path':'unicode.js','sha256':sha(raw)}],lambda _:raw,[application])
        value = {'claims':[],'limitations':[],**{name:{
            'primary_source':{'citation_id':'source:unicode.js','start_line':1,'end_line':1},
            'supporting_sources':[{'citation_id':'source:unicode.js','start_line':2,'end_line':2}],
            'claim':{'type':'observation','text':'Model text unchanged.'}} for name in REVIEW_FIELDS}}
        canonical = contract.validate_explanation(value,refs)
        for claim in canonical['claims']:
            self.assertEqual(claim['citation_ids'],['source:unicode.js'])
            self.assertEqual(claim['source_expressions'],[
                {'citation_id':'source:unicode.js','expression':('é'*1023+'\r\n')},
                {'citation_id':'source:unicode.js','expression':'const value = 1;\r\n'}])
            self.assertEqual(len(claim['source_expressions'][0]['expression'].encode()),2048)
        for span in ((1,2),(3,3)):
            bad = copy.deepcopy(value)
            bad[REVIEW_FIELDS[0]]['primary_source'].update(start_line=span[0],end_line=span[1])
            with self.subTest(span=span),self.assertRaisesRegex(ValueError,'^model_output_invalid$'):
                contract.validate_explanation(bad,refs)
        oversized = ('é'*1024+'\n').encode()  # Only1025 characters, but2049 bytes.
        refs = contract.source_citations([{'path':'unicode.js','sha256':sha(oversized)}],lambda _:oversized,[application])
        bad = copy.deepcopy(value)
        for name in REVIEW_FIELDS:bad[name]['supporting_sources']=[]
        with self.assertRaisesRegex(ValueError,'^model_output_invalid$'):
            contract.validate_explanation(bad,refs)

    def test_no_silent_truncation_or_unsafe_zip_members(self):
        with patch.object(contract, 'MAX_ZIP_BYTES', 100), self.assertRaisesRegex(ValueError, '^analysis_resource_limit$'):
            contract.export_report({'job_id': 'id'}, {'application': self.application}, self.claims, self.citations)
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.export_report({'job_id': '../bad'}, {'application': self.application}, self.claims, self.citations)
        citations = copy.deepcopy(self.citations)
        citations[0]['path'] = '../evil'
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            contract.export_report({'job_id': 'id'}, {'application': self.application}, self.claims, citations)


if __name__ == '__main__':
    unittest.main()
