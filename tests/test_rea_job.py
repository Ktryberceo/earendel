"""Capability orchestration and common transport tests; no real model or target."""
import asyncio
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rea_job as rea_job_api
from rea_job import ReaJob, explanation_context, explanation_source_selection, explanation_review_sources, explanation_user_content, explanation_review_instructions, EXPLANATION_REVIEW_ORDER, EXPLANATION_REVIEW_CRITERIA, MODEL_CALL_LIMIT, MODEL_EXPLANATION_RESPONSE_SHAPE, QUESTION_REFERENCE_HEADING, REVIEW_FOCUS_HEADING, MODEL_REVIEW_FOCUS_POLICY, explanation_review_user_content, run_owned
from rea_intent import rea_request
from developer_jobs import generate_structured
from rea_contract import REVIEW_FIELDS, REVIEW_TEXT_MAX_CHARS, explanation_schema, validate_explanation
from test_rea_contract import record


# Historical21 identities; asserted phase SYSTEM digests migrated for Method31.
SYSTEM_HASHES_21 = {
    "input_transformations_review": "c520d6794296db554e67370a3723337242da99439fb4d643cdb58e689158e87f",
    "main_window_creation_review": "5f49830a4bb5cb27c61c4dff89371969069b1d719f1293aae399a4627c0f863a",
    "main_window_document_load_call_review": "21d5cd0b8c60f0a50a3efc42da370d547df287f53de312829b821ef2e0afb5f8",
    "main_window_preload_configuration_review": "c9429f4652243572a2fe06fb6e26cdbfbd6afe6066b9db1e3ba1728b3f9d4a54",
    "renderer_async_completion_review": "1d36276a5fb30999e6f70eb9e186e4a0cebb3ecca9340993bb450d4bf0d9fb18",
    "renderer_result_property_use_review": "0ec9366b0eefbdd03989d6c5f292aa0516ada92db247291b814dcc6491be10b7",
    "disk_write_operations_review": "857ac46e149cae4861be8a36ea7a8445df807fe5c2f2572d44e1b8ea68b46eda",
    "feature_path_review": "1622c47c450416da8f3ba7c7f15e062937e410add9edbda0bcce855fb828ed02"
}


# USER29 unchanged; schema24 order and SYSTEM28 Method explicitly migrated for BUILD31.
INPUT_SNAPSHOTS_24 = {
    "selection": {
        "user_sha256": "91ef85c13eb8c2266758829f5bd5a36fde798b27d3a31f631623ea6272afd8f9",
        "system_sha256": "1354724b95d780e6311734eee2d6a8c457cff1682f5a7c62cf602b88d0c55f5a",
        "schema_insertion_sha256": "9d1d574d7ce7b23361f854708f1139be52fa55f2752eca76fba39978d58c84f8"
    },
    "input_transformations_review": {
        "user_sha256": "f8ad726367637384aa794bfad45d7fd33c8c9e03cbc5359c432e36b34bdbf956",
        "system_sha256": "c520d6794296db554e67370a3723337242da99439fb4d643cdb58e689158e87f",
        "schema_insertion_sha256": "3382d528ef962adbfe67a77ec555950636a048093dc42b7be9c20dba81779c8e"
    },
    "main_window_creation_review": {
        "user_sha256": "fe98d4c4c4920403af837a0ce462e7b7e2f18b45a28b35f1b1591f5dcda9754a",
        "system_sha256": "5f49830a4bb5cb27c61c4dff89371969069b1d719f1293aae399a4627c0f863a",
        "schema_insertion_sha256": "66ee91f53d6c83cfb9efbe7381786a2963816fa412aa12d643ccccd5b168d8fe"
    },
    "main_window_document_load_call_review": {
        "user_sha256": "b30130153d36930d7adcda510f9cee3fc293063cb0426c2b600dcd78282f9b76",
        "system_sha256": "21d5cd0b8c60f0a50a3efc42da370d547df287f53de312829b821ef2e0afb5f8",
        "schema_insertion_sha256": "e75bc7357dc5d7db7fddac2977003734b193d06158e93f7c06e3f81376541b11"
    },
    "main_window_preload_configuration_review": {
        "user_sha256": "10b3517bb615de0ea9e579a51cd0f97a85a5374056c76d789750b44812ce2e9d",
        "system_sha256": "c9429f4652243572a2fe06fb6e26cdbfbd6afe6066b9db1e3ba1728b3f9d4a54",
        "schema_insertion_sha256": "e09b8ee34788c9f4559262b4ced4676361a3e88b82bdcbeab80b2101884e0b02"
    },
    "renderer_async_completion_review": {
        "user_sha256": "ba62849f4fdde724c3556c279378bd49202c5c93aa79afd715405d241a8d5eba",
        "system_sha256": "c6283fda15d690f31c6b6b435259a4ef542816a5a9910d3a7d09e049236b6823",
        "schema_insertion_sha256": "2e0dda82da12ce7da2b8c279318dd80c9eb64004c0a5860e45f469c70737de0a"
    },
    "renderer_result_property_use_review": {
        "user_sha256": "0766745c40cf2034fa608ae81b4fdc5aec56406682c9ca671d91ee1861dc34e1",
        "system_sha256": "73596ba5f980635914d908bcc8891ca8859c86186b208435025af915da59d788",
        "schema_insertion_sha256": "3ab7736951738934035b2dc6891189198d795bc745beb04a69bfb52366ccca1c"
    },
    "disk_write_operations_review": {
        "user_sha256": "4b42b4596a872592b854d35a0e6966a64a9bd1c02044a0a0327a18344dddfe8a",
        "system_sha256": "857ac46e149cae4861be8a36ea7a8445df807fe5c2f2572d44e1b8ea68b46eda",
        "schema_insertion_sha256": "16b5f4ecb40ff9934e4e1aa39dc4290df89097d5fbf9384159f890bf05da995b"
    },
    "feature_path_review": {
        "user_sha256": "d0e5ba4c31ca2a425275fc7e304f8d841067bfd9c2cd56d2631c3657f1139f03",
        "system_sha256": "7f58377dca87dcea7ec7d88bb2928e2bd15caab96cf7d4879c7122557c4c2ec1",
        "schema_insertion_sha256": "a8713fe5f065d50d2f40d48010ec1432b4b0281ef1bbebecc3892b07b34dcc43"
    }
}

# BUILD32 changes only the eight USER footers; earlier prefix/SYSTEM/schema goldens stay exact.
FOOTER_HASHES_32 = {
    "input_transformations_review": "81948170e8cadbe850c723a46b3361219ea8379c2722804de39325e4178f4465",
    "main_window_creation_review": "194a2ce3c74199011076f97e4db8fa5d2696b9e678cc0779889464ec2faeb368",
    "main_window_document_load_call_review": "c1edc3f42bfea9ccef7fecf77178ba38d44409af58f878eaa243cc7311b86eb0",
    "main_window_preload_configuration_review": "931d27c491b0f41106793d500246985b9c99d7ecac395455a6c345a192d20f40",
    "renderer_async_completion_review": "0cdbe78d9350f70265f91b517b819990c21f7168511fd276e8f017de7e39669d",
    "renderer_result_property_use_review": "172818c970267db4c682507239bd76e7c4a5f105633b94d1e4149b6a7b85e21b",
    "disk_write_operations_review": "0c97f3fb3976a933bac7aae9bf689470925f77dfea3bb83cf25199889af88480",
    "feature_path_review": "593dd7b01a50cd302a6ee6408f6664faf2eab392859238c55f873140f7502017"
}

# Explicit33 migration: handler-binding descriptor in eight USER inputs; only feature/disk criteria change.
# Historical32/31/24 values above remain intact and are checked by the migration proof.
INPUT_SNAPSHOTS_33 = {
    "selection": {
        "user_sha256": "91ef85c13eb8c2266758829f5bd5a36fde798b27d3a31f631623ea6272afd8f9",
        "system_sha256": "1354724b95d780e6311734eee2d6a8c457cff1682f5a7c62cf602b88d0c55f5a",
        "schema_insertion_sha256": "9d1d574d7ce7b23361f854708f1139be52fa55f2752eca76fba39978d58c84f8"
    },
    "input_transformations_review": {
        "user_sha256": "7ecbdab4fb734d320012159b30d3bd69aa6cfc9b1ce49d8b4ccc4267cd2ad0d4",
        "system_sha256": "c520d6794296db554e67370a3723337242da99439fb4d643cdb58e689158e87f",
        "schema_insertion_sha256": "3382d528ef962adbfe67a77ec555950636a048093dc42b7be9c20dba81779c8e",
        "footer_sha256": "81948170e8cadbe850c723a46b3361219ea8379c2722804de39325e4178f4465"
    },
    "main_window_creation_review": {
        "user_sha256": "547e586c3277441dc1cdc5c09eced3fc4a5a35c29f321cf14030cad61546a16a",
        "system_sha256": "5f49830a4bb5cb27c61c4dff89371969069b1d719f1293aae399a4627c0f863a",
        "schema_insertion_sha256": "66ee91f53d6c83cfb9efbe7381786a2963816fa412aa12d643ccccd5b168d8fe",
        "footer_sha256": "194a2ce3c74199011076f97e4db8fa5d2696b9e678cc0779889464ec2faeb368"
    },
    "main_window_document_load_call_review": {
        "user_sha256": "ca731775334a8f303296bdb10473d94edef122ca9825add7d86add68de672272",
        "system_sha256": "21d5cd0b8c60f0a50a3efc42da370d547df287f53de312829b821ef2e0afb5f8",
        "schema_insertion_sha256": "e75bc7357dc5d7db7fddac2977003734b193d06158e93f7c06e3f81376541b11",
        "footer_sha256": "c1edc3f42bfea9ccef7fecf77178ba38d44409af58f878eaa243cc7311b86eb0"
    },
    "main_window_preload_configuration_review": {
        "user_sha256": "c011a16ba66fd5c44585d74808bd0480f00f6f1ac44d5b0dcaa51eb157819704",
        "system_sha256": "c9429f4652243572a2fe06fb6e26cdbfbd6afe6066b9db1e3ba1728b3f9d4a54",
        "schema_insertion_sha256": "e09b8ee34788c9f4559262b4ced4676361a3e88b82bdcbeab80b2101884e0b02",
        "footer_sha256": "931d27c491b0f41106793d500246985b9c99d7ecac395455a6c345a192d20f40"
    },
    "renderer_async_completion_review": {
        "user_sha256": "b8fea4b315d292ca03ddcddd46850cea48514d17e15a81093c39cc7d8fac47dc",
        "system_sha256": "c6283fda15d690f31c6b6b435259a4ef542816a5a9910d3a7d09e049236b6823",
        "schema_insertion_sha256": "2e0dda82da12ce7da2b8c279318dd80c9eb64004c0a5860e45f469c70737de0a",
        "footer_sha256": "0cdbe78d9350f70265f91b517b819990c21f7168511fd276e8f017de7e39669d"
    },
    "renderer_result_property_use_review": {
        "user_sha256": "8408ae369d8c9043c6757a21671d73ff161beafd01353d5a9e276703a9a9d377",
        "system_sha256": "73596ba5f980635914d908bcc8891ca8859c86186b208435025af915da59d788",
        "schema_insertion_sha256": "3ab7736951738934035b2dc6891189198d795bc745beb04a69bfb52366ccca1c",
        "footer_sha256": "172818c970267db4c682507239bd76e7c4a5f105633b94d1e4149b6a7b85e21b"
    },
    "disk_write_operations_review": {
        "user_sha256": "22403396f48afcf383eecb0cb64b7dfd3d2300565f3e35250d71fdbbe7977300",
        "system_sha256": "ba20e0016930dba8929c8744987e94fba7b137de0b0046e67d74d4f79bb35d68",
        "schema_insertion_sha256": "16b5f4ecb40ff9934e4e1aa39dc4290df89097d5fbf9384159f890bf05da995b",
        "footer_sha256": "1a1397219b8a6f738dfd0a55904b3ed4783595188e19f68dbbb68ca9dc682268"
    },
    "feature_path_review": {
        "user_sha256": "e5ed8aaae6db0a76b67ccd06446d05346757fa5a7dabe90c25746b7261f05a34",
        "system_sha256": "b00382b651b9db1c709697a44fafd04a7a36b86e9a8af675300329a955082822",
        "schema_insertion_sha256": "a8713fe5f065d50d2f40d48010ec1432b4b0281ef1bbebecc3892b07b34dcc43",
        "footer_sha256": "b977338d97fc1cd6aa4aba7993dfb9a0524165d70a67fe8070e55c88a42893d7"
    }
}

# Explicit34 USER-only migration; every earlier golden above remains preserved.
USER_HASHES_34 = {
    "input_transformations_review": "e88b0b0323220f993c46dcfd9345df7866c1e3958f868f40212c7ddea29c6dce",
    "main_window_creation_review": "3a254b87e46d18f1b1e795b83c3e6cafaf6c27077ba8a299706fa3a5d8a518c2",
    "main_window_document_load_call_review": "dbd96b528541ec97a60e74bcd4d4b13ba3c09e67e64754929e0789cee3f99c54",
    "main_window_preload_configuration_review": "5effa0c0419d8a055f6c5e6f100a911dd25e3691f3ab203d77a4e43347bf08cf",
    "renderer_async_completion_review": "b211e2e5c36d840584f749d746ed87ceef71b49e3a64593e11d10f386815bd69",
    "renderer_result_property_use_review": "69897fe92c03dfcfad9b6b5017471864e461df5a870851972d36cc67bc949623",
    "disk_write_operations_review": "26f0d30339f7238a30d0d626bd30ecb791a10c5dcaab52fafa926f13271d9956",
    "feature_path_review": "57db7c26b4264ccb96d2132e9372b178f209c62111918f44390d960efaf8434b"
}

def source_reviews(citation_id, text):
    """Synthetic source-range selections, never a semantic oracle."""
    return {name: {'primary_source': {'citation_id': citation_id, 'start_line': 1,
                                     'end_line': len(text.splitlines(keepends=True))},
                   'supporting_sources': [],
                   'claim': {'type': 'unknown', 'text': 'Revisione sintetica non qualificante: ' + name}}
            for name in REVIEW_FIELDS}


def joined_source(source):
    return ''.join(line for _, line in source['lines'])


def atomic_review_name(messages):
    names = [name for name in REVIEW_FIELDS if '\n' + name + ':' in messages[0]['content']]
    assert len(names) == 1
    return names[0]


def atomic_response(messages):
    source = model_data(messages[-1]['content'])['evidence_view']['sources'][0]
    return source_reviews(source['citation_id'], joined_source(source))[atomic_review_name(messages)]


def display_parts(content):
    """Independent metadata-first decoder; source fences bound the host footer."""
    markers = ('### Domanda e seed selezionato\n', QUESTION_REFERENCE_HEADING)
    begin = min(content.index(marker) for marker in markers if marker in content)
    raw = content[begin:].encode()
    heading = next(marker.encode() for marker in markers if raw.startswith(marker.encode()))
    end = raw.index(b'\n', len(heading))
    result = json.loads(raw[len(heading):end])
    marker = '### Metadati REA — inventario e limiti\n'.encode()
    cursor = end + 2
    assert raw[cursor:].startswith(marker)
    cursor += len(marker)
    end = raw.index(b'\n', cursor)
    result.update(json.loads(raw[cursor:end]))
    cursor = raw.index(b'\n\n### Fonte ', end) + 2
    sources = []
    while raw[cursor:].startswith(b'### Fonte '):
        end = raw.index(b'\n', cursor)
        header = json.loads(raw[cursor + len(b'### Fonte '):end])
        cursor = end + 1
        end = raw.index(b'\n', cursor)
        fence = raw[cursor:end]
        assert len(fence) >= 3 and fence == b'`' * len(fence)
        cursor = end + 1
        closing = b'\n' + fence
        end = raw.index(closing, cursor)
        lines = []
        for numbered in raw[cursor:end].decode().splitlines(keepends=True):
            number, separator, line = numbered.partition(' | ')
            assert separator and number.isdecimal()
            lines.append([int(number), line])
        sources.append({'citation_id': header['citation_id'], 'path': header['path'], 'lines': lines})
        cursor = end + len(closing)
        if raw[cursor:].startswith(b'\n\n### Fonte '):
            cursor += 2
        else:
            break
    result['evidence_view']['sources'] = sources
    return result, begin, begin + len(raw[:cursor].decode())


def split_focus_footer(content):
    if content.startswith('{'):
        return content, ''
    _, _, end = display_parts(content)
    footer = content[end:]
    assert not footer or footer.startswith(REVIEW_FOCUS_HEADING)
    return content[:end], footer


def original_context(content):
    _, begin, end = display_parts(content)
    return content[begin:end]


def without_semantic_metadata(content):
    """Compare projected29 USER goldens without the separate semantic field."""
    if content.startswith('{'):
        return content
    marker = '### Metadati REA — inventario e limiti\n'
    position = content.index(marker) + len(marker)
    end = content.index('\n', position)
    metadata = json.loads(content[position:end])
    metadata['evidence_view'].pop('semantic_operations', None)
    return content[:position] + json.dumps(metadata, ensure_ascii=False, sort_keys=True,
                                          separators=(',', ':'), allow_nan=False) + content[end:]


def model_data(content):
    if content.startswith('{'):
        return json.loads(content)
    return display_parts(content)[0]


# These tests exercise the plan context's overflow, compaction and fallbacks with fixtures sized
# for the 27648-byte budget of the old 32768 window, so they run at that budget. The production
# budget of the 262144 window (256K for every service, 2026-10-29) is pinned and exercised in
# test_context_budget_256k.py.
MECHANICS_BUDGET = 27648
import developer_jobs as _budget_jobs  # noqa: E402
import rea_job as _budget_rea  # noqa: E402
_BUDGET_PATCHES = [patch.object(_budget_jobs, 'CONTEXT_BYTES', MECHANICS_BUDGET), patch.object(_budget_rea, 'CONTEXT_BYTES', MECHANICS_BUDGET)]


def setUpModule():
    for budget_patch in _BUDGET_PATCHES:
        budget_patch.start()


def tearDownModule():
    for budget_patch in reversed(_BUDGET_PATCHES):
        budget_patch.stop()


class FakeAdapter:
    """Explicit synthetic boundary; runtime qualification uses the real adapter."""
    last = None
    def __init__(self, workspace, job_id, cancel_event=None):
        type(self).last = self
        self.workspace, self.job_id = workspace, job_id
        self.source_rows = workspace.list_files()
        self.source_fingerprint = 'f' * 64
        self.tool_manifest = {'kind': 'unit-fixture'}
        self.confinement_proof = {'kind': 'unit-fixture'}
        self.cleanup_proof = {'kind': 'unit-fixture'}
        self.records, self.traced, self._records = [], False, {}
        self.close = AsyncMock()
    def read_record(self, name):
        records = getattr(self, '_records', {})
        return b' \n' + json.dumps(records[name], ensure_ascii=False, indent=1).encode() + b'\n\n'
    def save_record(self, name, value):
        self._records[name] = value
        raw = self.read_record(name)
        self.records = [row for row in self.records if row['command'] != name] + [{
            'command': name, 'complete': True, 'exit_code': 0, 'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest(), 'evidence_id': value['evidence_id']}]
        return value
    async def prepare(self):
        pass
    async def analyze(self):
        value = record({'graph': {'nodes': [{'node_id': 'jag_node_' + 'b' * 64,
            'kind': 'ipc-channel', 'identity': {'strategy': 'artifact-local-key', 'key': 'notes:normalize'},
            'observations': []}], 'edges': []}, 'raw': 'x' * 40000})
        return self.save_record('application', value)
    async def view(self, application):
        value = record({'summary': {'nodes': 1}}, letter='b')
        return self.save_record('view', value)
    async def trace(self, application, seed):
        self.traced = True
        value = record({'seed_matches': [seed], 'paths': [], 'limitations': ['unit fixture']}, letter='c')
        return self.save_record('trace', value)


class ExplanationContextTests(unittest.TestCase):
    """Synthetic data-fidelity checks, not semantic or native qualification."""
    def fixture(self, has_window=False, awaits=False):
        source = ('async function consume() { const result = ' + ('await ' if awaits else '')
                  + 'bridge.read(); display(result.title); }\n')
        refs = [{'citation_id': 's1', 'kind': 'source', 'state': 'source', 'path': 'ui.js',
                 'start_line': 1, 'end_line': 1, 'sha256': hashlib.sha256(source.encode()).hexdigest(),
                 'text': source},
                {'citation_id': 'g1', 'kind': 'graph', 'state': 'inferred', 'path': 'ui.js',
                 'start_line': 1, 'end_line': 1, 'text': source, 'edge_id': 'edge-synthetic'}]
        role = {'node_id': 'role-synthetic', 'kind': 'electron-main', 'observations': [{
            'label': 'boot.js', 'properties': {'declared_path': 'boot.js', 'resolved_path':
                'boot.js' if has_window else None, 'resolution_status': 'resolved' if has_window else 'unresolved',
                'mechanism': 'package.json:main', 'limitations': []},
            'evidence': {'state': 'inferred'}}]}
        app = record({'summary': {'browser_windows': int(has_window), 'preload_entrypoints': 0},
                      'statistics': {'synthetic_modules': 2}, 'limitations': ['synthetic application scope'],
                      'graph': {'nodes': [role], 'edges': []}})
        view = record({'summary': {'nodes': 1}, 'coverage': {'status': 'partial'},
                       'limitations': ['synthetic view scope']}, letter='b')
        trace = record({'summary': {'paths': 1}, 'coverage': {'status': 'partial'},
                        'limitations': ['synthetic trace scope'], 'graph': {'nodes': [], 'edges': []}}, letter='c')
        return trace, refs, app, view

    def test_global_overview_projection_keeps_all_local_qualifications_and_seed(self):
        trace, refs, app, view = self.fixture()
        trace['normalized_result']['seed'] = {'seed': 'synthetic-seed'}
        semantic = {'available': True, 'nodes': [['read', 'receiver.field']],
            'unknowns': [[0, 'receiver', 'unresolved']],
            'contexts': [['syntax', 'inferred', 'high', {'sha256': 'a' * 64},
                          {'status': 'partial'}, ['context limitation']]],
            'coverage': {'status': 'partial', 'families': [{'status': 'unknown'}]},
            'limitations': ['await is syntax only', 'receiver unresolved']}
        before = copy.deepcopy((trace, refs, app, view, semantic))
        context = explanation_context(trace, refs, app, view, semantic_operations=semantic)
        self.assertNotIn('application_overview', context)
        self.assertNotIn('view_coverage', context)
        self.assertEqual(context['trace'], {'seed': trace['normalized_result']['seed']})
        self.assertNotIn('semantic_operations', context)
        self.assertIn('omitted together from model input', context['projection']['scope'])
        self.assertEqual(context['projection']['omitted_fields'], [
            'entrypoint_roles', 'edges', 'edge_columns', 'application_overview',
            'view_coverage', 'trace.summary', 'trace.coverage', 'trace.limitations',
            'semantic_operations'])
        self.assertIn('report/audit', context['projection']['scope'])
        self.assertIn('neither absence, completeness nor runtime behavior', context['projection']['scope'])
        self.assertEqual((trace, refs, app, view, semantic), before)

    def test_semantic_projection_is_explicit_data_without_rewriting_sources_or_other_inventory(self):
        trace, refs, app, view = self.fixture()
        before = copy.deepcopy((trace, refs, app, view))
        ordinary = explanation_context(trace, refs, app, view)
        # Synthetic boundary data only; the contract suite checks actual REA
        # identities, ranges, UTF16 and semantic-graph qualifications.
        semantic = {'available': True, 'node_columns': ['operation_kind', 'label'],
            'nodes': [['read', 'title'], ['write', 'output'], ['task', 'await']],
            'projection': {'scope': 'Synthetic syntax data, not a semantic verdict.'}}
        enriched = explanation_context(trace, refs, app, view, semantic_operations=semantic)
        self.assertNotIn('semantic_operations', enriched)
        self.assertEqual(enriched, ordinary)
        self.assertIn('semantic_operations', enriched['projection']['omitted_fields'])
        self.assertEqual((trace, refs, app, view), before)
        formatted = explanation_user_content({'question': 'Synthetic question.',
            'selected_seed': {'seed': 'synthetic'}, 'evidence_view': enriched})
        decoded = model_data(formatted)
        self.assertNotIn('semantic_operations', decoded['evidence_view'])
        self.assertIn('omission is not absence', decoded['evidence_view']['projection']['scope'])
        self.assertEqual(decoded['evidence_view']['sources'], ordinary['sources'])

    def test_missing_overview_is_explicitly_omitted_without_fabricating_zero_counts(self):
        trace, refs, _, _ = self.fixture()
        context = explanation_context(trace, refs)
        self.assertNotIn('application_overview', context)
        self.assertNotIn('view_coverage', context)
        self.assertIn('application_overview', context['projection']['omitted_fields'])
        self.assertNotIn('browser_windows', json.dumps(context))
        empty_app = record({'graph': {'nodes': [], 'edges': []}})
        self.assertEqual(explanation_context(trace, refs, application=empty_app), context)

    def test_global_overview_is_omitted_but_source_changes_reach_context_without_mutation(self):
        first = self.fixture(has_window=False, awaits=False)
        second = self.fixture(has_window=True, awaits=True)
        snapshots = copy.deepcopy((first, second))
        contexts = [explanation_context(trace, refs, application=app, view=view)
                    for trace, refs, app, view in (first, second)]
        self.assertEqual((first, second), snapshots)
        for context, (_, refs, app, view) in zip(contexts, (first, second)):
            self.assertNotIn('application_overview', context)
            self.assertNotIn('view_coverage', context)
            self.assertEqual(context['projection']['omitted_fields'], [
                'entrypoint_roles', 'edges', 'edge_columns', 'application_overview',
                'view_coverage', 'trace.summary', 'trace.coverage', 'trace.limitations',
            'semantic_operations'])
            self.assertIn('complete original Evidence', context['projection']['scope'])
            self.assertEqual(context['trace'], {'seed': None})
            source_rows = context['sources']
            self.assertEqual(len(source_rows), 1)
            self.assertEqual(joined_source(source_rows[0]), refs[0]['text'])
            self.assertEqual(source_rows, [{'citation_id': refs[0]['citation_id'], 'path': refs[0]['path'],
                                           'lines': [[1, refs[0]['text']]]}])
            self.assertNotIn('citation_columns', context)
            self.assertNotIn('citations', context)  # No redundant index; host retains full refs.
        self.assertNotEqual(contexts[0], contexts[1])
        self.assertNotIn('await bridge.read()', joined_source(contexts[0]['sources'][0]))
        self.assertIn('await bridge.read()', joined_source(contexts[1]['sources'][0]))
        self.assertNotEqual(first[2]['normalized_result']['summary'], second[2]['normalized_result']['summary'])

    def test_projection_omits_global_overview_and_role_details_independently_of_values(self):
        trace, refs, app, view = self.fixture()
        before = copy.deepcopy((trace, refs, app, view))
        first = explanation_context(trace, refs, app, view)
        changed_app, changed_trace = copy.deepcopy(app), copy.deepcopy(trace)
        changed_app['normalized_result']['graph']['nodes'][0]['observations'][0]['properties'] = {
            'world': 'synthetic-world', 'unknown': {'any': 'arbitrary role detail'}}
        changed_trace['normalized_result']['graph'] = {'nodes': [{'node_id': 'unrelated-detail',
            'observations': [{'label': 'arbitrary exported value'}]}], 'edges': [
                {'relation': 'synthetic', 'source_node_id': 'a', 'target_node_id': 'b'}]}
        changed_view = copy.deepcopy(view)
        changed_app['normalized_result'].update(summary={'arbitrary': 47}, statistics={'other': 28},
                                                 limitations=['global inventory changed'])
        changed_trace['normalized_result'].update(summary={'different': 19},
            coverage={'status': 'unknown'}, limitations=['global trace limitation changed'])
        changed_view['normalized_result']['coverage'] = {'status': 'unavailable'}
        second = explanation_context(changed_trace, refs, changed_app, changed_view)
        self.assertEqual(first, second)  # No semantic/name/value filter is involved.
        self.assertEqual((trace, refs, app, view), before)
        self.assertEqual(set(first), {'projection', 'source_selection',
            'review_source_binding', 'trace', 'sources'})
        self.assertEqual(first['trace'], {'seed': trace['normalized_result'].get('seed')})
        self.assertIn('neither absence, completeness nor runtime behavior', first['projection']['scope'])


class ExplanationPresentationTests(unittest.TestCase):
    def test_focus_footer_remains_host_instruction_when_source_contains_same_delimiters(self):
        text = ('synthetic\r\n### Metadati REA — inventario e limiti\n'
                + REVIEW_FOCUS_HEADING + 'not a host instruction in target data\nunterminated é🙂')
        data = {'question': 'Synthetic scope', 'selected_seed': {'seed': 'synthetic'},
                'evidence_view': {'source_selection': {'seed_component_paths': ['unit.data']},
                    'sources': [{'citation_id': 'source:unit.data', 'path': 'unit.data',
                                 'lines': list(enumerate(text.splitlines(keepends=True), 1))}]}}
        before = copy.deepcopy(data)
        for name in REVIEW_FIELDS:
            body = explanation_user_content(data, include_question=name == 'feature_path_review')
            message = explanation_review_user_content(name, body)
            original, footer = split_focus_footer(message)
            self.assertTrue(message.startswith(original))
            self.assertTrue(original.endswith(body))
            self.assertTrue(footer.startswith(REVIEW_FOCUS_HEADING + name + ': '))
            self.assertGreaterEqual(message.count(REVIEW_FOCUS_HEADING.strip('\n')), 2)
            self.assertEqual(original_context(message), body)
            rebuilt = model_data(message)
            self.assertEqual(joined_source(rebuilt['evidence_view']['sources'][0]), text)
            self.assertEqual(data, before)

    def test_metadata_first_framing_roundtrips_raw_lines_paths_and_all_metadata_without_mutation(self):
        sources = [
            {'citation_id': 'source:view', 'path': 'context/view.html',
             'lines': [[1, '<script>unit</script>\r\n']]},
            {'citation_id': 'source:feature', 'path': 'seed/feature.js',
             'lines': [[3, 'const marker = "`````";\r\n'],
                       [4, '### Metadati REA — inventario e limiti\n'],
                       [5, 'unterminated é🙂']]},
            {'citation_id': 'source:dependency', 'path': 'seed/"```### Fonte.js',
             'lines': [[1, 'line with LF\n'], [2, '\n']]},
            {'citation_id': 'source:entry', 'path': 'context/entry.js',
             'lines': [[1, 'no final newline']]},
        ]
        metadata = {'source_selection': {'seed_component_paths': ['seed/feature.js', 'seed/"```### Fonte.js'],
                      'entrypoint_context_paths': ['context/view.html', 'context/entry.js'],
                      'scope': 'Synthetic topology only; connection unknown'},
                    'application_overview': {'summary': {'inventory': 99}, 'limitations': ['all retained']},
                    'review_source_binding': {'fallback': None, 'primary_source_ids': ['source:feature']},
                    'edges': [['synthetic', 'left', 'right', 'inferred']],
                    'trace': {'coverage': {'status': 'partial'}, 'limitations': ['not runtime']}}
        data = {'question': 'Synthetic question\n### Fonte "not a header"',
                'selected_seed': {'seed': 'synthetic'}, 'evidence_view': {**metadata, 'sources': sources}}
        before = copy.deepcopy(data)
        formatted = explanation_user_content(data)
        self.assertEqual(data, before)
        specialist = explanation_user_content(data, include_question=False)
        self.assertEqual(data, before)
        self.assertEqual(specialist.split('\n', 2)[2], formatted.split('\n', 2)[2])
        projected = model_data(specialist)
        self.assertNotIn('question', projected)
        self.assertEqual(projected['question_sha256'], hashlib.sha256(data['question'].encode()).hexdigest())
        self.assertEqual(projected['selected_seed'], data['selected_seed'])
        rebuilt = model_data(formatted)
        self.assertEqual({k: v for k, v in rebuilt['evidence_view'].items() if k != 'sources'}, metadata)
        self.assertEqual(rebuilt['question'], data['question'])
        self.assertEqual(rebuilt['selected_seed'], data['selected_seed'])
        expected = [sources[1], sources[2], sources[0], sources[3]]
        self.assertEqual(rebuilt['evidence_view']['sources'], expected)
        self.assertEqual([joined_source(s).encode() for s in rebuilt['evidence_view']['sources']],
                         [joined_source(s).encode() for s in expected])
        self.assertLess(formatted.index('### Metadati REA — inventario e limiti\n{'), formatted.index('3 | const marker'))
        self.assertIn('\n``````\n3 | ', formatted)  # Fence exceeds target backtick run.
        self.assertNotIn('"sources":', formatted)  # Full sources occur once, outside metadata JSON.
        for source in sources:
            for number, line in source['lines']:
                self.assertEqual(formatted.count(str(number) + ' | ' + line), 1)


def topology_fixture():
    """Synthetic graph topology, with inert writing code outside the seed."""
    sources = {'feature.js': 'const feature = input => input;\n',
               'dependency.js': 'exports.value = 1;\n',
               'view.html': '<script src="screen.js"></script>\n',
               'screen.js': 'document.title = "unit";\n',
               'unrelated.js': 'require("node:fs").writeFileSync("never-executed", "unit");\n'}
    def node(node_id, path=None, kind='javascript-module', **properties):
        evidence = {'state': 'observed', 'location': {'available': bool(path),
            'value': {'kind': 'artifact-path', 'path': path} if path else None}}
        return {'node_id': node_id, 'kind': kind, 'observations': [{
            'label': path or node_id, 'properties': properties, 'evidence': evidence}]}
    nodes = [node('root', kind='artifact'), node('entry', 'feature.js', 'electron-main',
                 resolved_path='feature.js', resolution_status='resolved'),
             node('feature', 'feature.js'), node('seed', 'feature.js', 'ipc-channel', channel='unit:feature'),
             node('dependency', 'dependency.js'), node('view', 'view.html', 'electron-renderer',
                 resolved_path='view.html', resolution_status='resolved'),
             node('screen', 'screen.js'), node('writer', 'unrelated.js')]
    edges = []
    def edge(source, target, relation):
        edges.append({'edge_id': 'edge-' + str(len(edges)), 'source_node_id': source,
                      'target_node_id': target, 'relation': relation,
                      'evidence': {'state': 'inferred'}})
    edge('entry', 'feature', 'maps_to')
    edge('feature', 'seed', 'contains')
    edge('feature', 'dependency', 'imports')
    edge('view', 'screen', 'loads')
    edge('writer', 'feature', 'imports')  # Incoming dependency must not pull its caller in.
    for target in ('entry', 'feature', 'seed', 'dependency', 'view', 'screen', 'writer'):
        edge('root', target, 'contains')  # Inventory must not expand the whole artifact.
    asset = next(item for item in nodes if item['node_id'] == 'screen')
    asset['kind'] = 'javascript-asset'
    digest = hashlib.sha256(sources['screen.js'].encode()).hexdigest()
    asset['identity'] = {'strategy': 'content-digest', 'sha256': digest}
    asset['observations'][0]['properties'].update(path='screen.js', file_kind='javascript',
                                                  bytes=len(sources['screen.js'].encode()))
    asset['observations'][0]['evidence']['artifact'] = {'available': True, 'sha256': digest}
    next(item for item in edges if item['relation'] == 'loads')['properties'] = {
        'resolution_status': 'resolved', 'resolved_path': 'screen.js'}
    application = record({'graph': {'nodes': nodes, 'edges': edges},
                          'summary': {'inventory_modules': len(nodes)},
                          'raw_inventory_source': sources['unrelated.js']})
    trace = record({'graph': copy.deepcopy(application['normalized_result']['graph']),
                    'seed_matches': [{'node_id': 'seed'}], 'coverage': {'status': 'partial'}}, letter='c')
    refs = [{'citation_id': 'source:' + path, 'path': path, 'kind': 'source', 'state': 'source',
             'text': text, 'start_line': 1, 'end_line': 1,
             'sha256': hashlib.sha256(text.encode()).hexdigest()} for path, text in sources.items()]
    return application, trace, refs, sources


class SourceSelectionTests(unittest.TestCase):
    def test_caller_binding_requires_resolved_role_load_and_verified_script_asset(self):
        app, _, refs, _ = topology_fixture()
        before = copy.deepcopy((app, refs))
        bindings, note = rea_job_api.explanation_caller_sources(app, refs)
        self.assertEqual((app, refs), before)
        self.assertEqual(set(bindings), {'renderer_async_completion_review', 'renderer_result_property_use_review'})
        self.assertTrue(all(ids == ['source:screen.js'] for ids in bindings.values()))
        self.assertEqual(note['eligible_script_paths'], ['screen.js'])
        self.assertIsNone(note['fallback'])
        self.assertIn('not feature reachability', note['scope'])

    def test_caller_binding_renames_paths_and_keeps_every_verified_candidate(self):
        app, _, refs, _ = topology_fixture()
        graph = app['normalized_result']['graph']
        second = copy.deepcopy(next(node for node in graph['nodes'] if node['node_id'] == 'screen'))
        second['node_id'] = 'second-script'
        second['observations'][0]['properties']['path'] = 'second.data'
        second['observations'][0]['evidence']['location']['value']['path'] = 'second.data'
        graph['nodes'].append(second)
        graph['edges'].append({'source_node_id': 'view', 'target_node_id': 'second-script', 'relation': 'loads',
                              'properties': {'resolution_status': 'resolved', 'resolved_path': 'second.data'}})
        refs.append({**next(ref for ref in refs if ref['path'] == 'screen.js'),
                     'path': 'second.data', 'citation_id': 'source:second.data'})
        def rename(value):
            if isinstance(value, dict):
                return {key: rename(item) for key, item in value.items()}
            if isinstance(value, list):
                return [rename(item) for item in value]
            if isinstance(value, str):
                return {'view.html': 'renamed/entry.data', 'screen.js': 'renamed/first.data',
                        'source:screen.js': 'source:renamed/first.data'}.get(value, value)
            return value
        app, refs = rename(app), rename(refs)
        bindings, note = rea_job_api.explanation_caller_sources(app, refs)
        self.assertEqual(note['resolved_renderer_role_paths'], ['renamed/entry.data'])
        self.assertEqual(note['eligible_script_paths'], ['renamed/first.data', 'second.data'])
        self.assertTrue(all(ids == ['source:renamed/first.data', 'source:second.data'] for ids in bindings.values()))
        self.assertNotIn('feature_path_review', bindings)

    def test_caller_unverified_role_load_kind_or_hash_falls_back_to_all_authorized_sources(self):
        for fault in ('role-kind', 'role-unresolved', 'load-unresolved', 'load-path',
                      'asset-kind', 'file-kind', 'asset-hash', 'observed-hash', 'bytes', 'source-hash'):
            app, _, refs, _ = topology_fixture()
            graph = app['normalized_result']['graph']
            role = next(node for node in graph['nodes'] if node['node_id'] == 'view')
            target = next(node for node in graph['nodes'] if node['node_id'] == 'screen')
            load = next(edge for edge in graph['edges'] if edge['relation'] == 'loads')
            if fault == 'role-kind': role['kind'] = 'artifact'
            elif fault == 'role-unresolved': role['observations'][0]['properties']['resolution_status'] = 'unknown'
            elif fault == 'load-unresolved': load['properties']['resolution_status'] = 'unknown'
            elif fault == 'load-path': load['properties']['resolved_path'] = 'not-authorized.js'
            elif fault == 'asset-kind': target['kind'] = 'javascript-module'
            elif fault == 'file-kind': target['observations'][0]['properties']['file_kind'] = 'html'
            elif fault == 'asset-hash': target['identity']['sha256'] = 'f' * 64
            elif fault == 'observed-hash': target['observations'][0]['evidence']['artifact']['sha256'] = 'f' * 64
            elif fault == 'bytes': target['observations'][0]['properties']['bytes'] += 1
            else: next(ref for ref in refs if ref['path'] == 'screen.js')['sha256'] = 'f' * 64
            with self.subTest(fault=fault):
                bindings, note = rea_job_api.explanation_caller_sources(app, refs)
                self.assertIsNotNone(note['fallback'])
                self.assertEqual(note['eligible_script_paths'], [])
                self.assertTrue(all(ids == [ref['citation_id'] for ref in refs] for ids in bindings.values()))
                self.assertNotIn('feature_path_review', bindings)

    def test_main_review_binding_uses_resolved_role_path_under_rename_and_explicit_fallback(self):
        app, _, refs, _ = topology_fixture()
        role = next(node for node in app['normalized_result']['graph']['nodes'] if node['node_id'] == 'entry')
        # A role can have been discovered in metadata outside the executable
        # main module. The source location must not override resolved_path.
        role['observations'][0]['evidence']['location']['value']['path'] = 'unrelated.js'
        bindings, coverage = explanation_review_sources(app, refs)
        self.assertEqual(len(bindings), 3)
        self.assertTrue(all(ids == ['source:feature.js'] for ids in bindings.values()))
        self.assertIsNone(coverage['fallback'])
        role['observations'][0]['properties']['resolved_path'] = 'new/main-unit.data'
        renamed = [{**ref, 'path': 'new/main-unit.data', 'citation_id': 'source:new/main-unit.data'}
                   if ref['path'] == 'feature.js' else ref for ref in refs]
        rebound, _ = explanation_review_sources(app, renamed)
        self.assertTrue(all(ids == ['source:new/main-unit.data'] for ids in rebound.values()))
        for unresolved in (True, False):
            partial = copy.deepcopy(app)
            if unresolved:
                partial['normalized_result']['graph']['nodes'][1]['observations'][0]['properties']['resolution_status'] = 'unresolved'
                candidates = renamed
            else:
                candidates = [ref for ref in renamed if ref['path'] != 'new/main-unit.data']
            fallback, note = explanation_review_sources(partial, candidates)
            self.assertEqual(fallback, {})
            self.assertIn('no_verified_resolved_main_role', note['fallback'])
            self.assertIn('neither feature connection', note['scope'])

    def test_topology_excludes_disconnected_write_but_follows_local_import_without_name_filters(self):
        app, trace, refs, sources = topology_fixture()
        before = copy.deepcopy((app, trace, refs))
        selection = explanation_source_selection(trace, refs, app)
        self.assertEqual((app, trace, refs), before)
        self.assertIsNone(selection['coverage']['fallback'])
        self.assertEqual(set(selection['coverage']['selected_paths']), set(sources) - {'unrelated.js'})
        self.assertEqual(selection['coverage']['seed_component_paths'], ['dependency.js', 'feature.js'])
        self.assertEqual(selection['coverage']['entrypoint_context_paths'], ['screen.js', 'view.html'])
        self.assertNotIn('root', selection['node_ids'])
        selected = [ref for ref in refs if ref['citation_id'] in selection['citation_ids']]
        context = explanation_context(trace, selected, app, selection=selection)
        self.assertEqual({row['path'] for row in context['sources']}, set(sources) - {'unrelated.js'})
        self.assertTrue(all(set(row) == {'citation_id', 'path', 'lines'} for row in context['sources']))
        self.assertNotIn(sources['unrelated.js'], json.dumps(context, ensure_ascii=False))
        self.assertNotIn('edges', context)
        self.assertNotIn('application_overview', context)
        self.assertIn('application_overview', context['projection']['omitted_fields'])
        self.assertIn('unselected inventory', context['source_selection']['scope'])
        self.assertIn('does not prove a connection', context['source_selection']['scope'])
        # Identical writing code becomes admitted when topology really imports
        # it. No content, basename or callee denylist may suppress that source.
        app['normalized_result']['graph']['edges'].append({'edge_id': 'connected-writer',
            'source_node_id': 'feature', 'target_node_id': 'writer', 'relation': 'imports'})
        connected = explanation_source_selection(trace, refs, app)
        self.assertIn('unrelated.js', connected['coverage']['selected_paths'])

    def test_renaming_source_paths_does_not_change_structural_selection(self):
        app, trace, refs, sources = topology_fixture()
        original = explanation_source_selection(trace, refs, app)
        names = {name: 'renamed/item-' + str(i) + '.data' for i, name in enumerate(sources)}
        def rename(value):
            if isinstance(value, dict):
                return {key: rename(item) for key, item in value.items()}
            if isinstance(value, list):
                return [rename(item) for item in value]
            return names.get(value, value) if isinstance(value, str) else value
        app, trace, refs = rename(app), rename(trace), rename(refs)
        renamed = explanation_source_selection(trace, refs, app)
        self.assertEqual(renamed['node_ids'], original['node_ids'])
        self.assertEqual(set(renamed['coverage']['selected_paths']),
                         {names[path] for path in original['coverage']['selected_paths']})

    def test_unresolved_roles_and_sparse_metadata_remain_explicit_not_complete(self):
        app, trace, refs, sources = topology_fixture()
        role = next(node for node in app['normalized_result']['graph']['nodes'] if node['node_id'] == 'view')
        role['observations'][0]['properties'].update(resolved_path=None, resolution_status='unresolved')
        role['observations'][0]['evidence']['location'] = {'available': False, 'value': None}
        app['normalized_result']['graph']['edges'] = [edge for edge in app['normalized_result']['graph']['edges']
                                                      if edge['relation'] != 'loads']
        selection = explanation_source_selection(trace, refs, app)
        selected = [ref for ref in refs if ref['citation_id'] in selection['citation_ids']]
        context = explanation_context(trace, selected, app, selection=selection)
        self.assertNotIn('entrypoint_roles', context)
        self.assertEqual(role['observations'][0]['properties']['resolution_status'], 'unresolved')
        self.assertNotIn('screen.js', selection['coverage']['selected_paths'])
        self.assertIn('not complete feature reachability', selection['coverage']['scope'])
        for sparse in ('seed', 'entrypoints'):
            partial_app, partial_trace = copy.deepcopy(app), copy.deepcopy(trace)
            if sparse == 'seed':
                partial_trace['normalized_result']['seed_matches'] = []
            else:
                for node in partial_app['normalized_result']['graph']['nodes']:
                    if node['kind'].startswith('electron-'):
                        node['kind'] = 'javascript-module'
            fallback = explanation_source_selection(partial_trace, refs, partial_app)
            with self.subTest(sparse=sparse):
                self.assertIsNotNone(fallback['coverage']['fallback'])
                self.assertEqual(set(fallback['coverage']['selected_paths']), set(sources))


class JobTests(unittest.IsolatedAsyncioTestCase):
    def fixture(self, source='exports.normalize = value => String(value).trim();\n'):
        raw = source.encode()
        rows = [{'path': 'main.cjs', 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}]
        workspace = SimpleNamespace(list_files=lambda: rows, read_file=lambda path: source)
        request = rea_request({'user_message': 'Analizza staticamente il progetto progetto-123456789abc: spiega normalize.'})
        async def generate(model, messages, schema, validator, timeout):
            self.assertIn('dati inerti', messages[0]['content'])
            if 'candidate_id' in schema['properties']:
                value = {'candidate_id': 's1', 'found': True}
            else:
                source_row = model_data(messages[-1]['content'])['evidence_view']['sources'][0]
                source_id, source_text = source_row['citation_id'], joined_source(source_row)
                name = atomic_review_name(messages)
                value = {name: source_reviews(source_id, source_text)[name]}
            return validator(value), {'unit_fixture': True}
        return workspace, request, {'files': rows}, generate

    def assert_atomic_requests(self, sent):
        self.assertEqual(len(sent), 9)
        self.assertEqual(MODEL_CALL_LIMIT, 9)
        self.assertEqual(EXPLANATION_REVIEW_ORDER, (*REVIEW_FIELDS[1:], REVIEW_FIELDS[0]))
        self.assertEqual(hashlib.sha256(sent[0][0][-1]['content'].encode()).hexdigest(),
                         '91ef85c13eb8c2266758829f5bd5a36fde798b27d3a31f631623ea6272afd8f9')
        for index, (messages, schema) in enumerate(sent):
            name = 'selection' if index == 0 else EXPLANATION_REVIEW_ORDER[index - 1]
            original, footer = split_focus_footer(messages[-1]['content'])
            self.assertEqual(hashlib.sha256(without_semantic_metadata(original).encode()).hexdigest(),
                             USER_HASHES_34.get(name, INPUT_SNAPSHOTS_33[name]['user_sha256']))
            self.assertEqual(hashlib.sha256(messages[0]['content'].encode()).hexdigest(),
                             INPUT_SNAPSHOTS_33[name]['system_sha256'])
            insertion = json.dumps(schema, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
            self.assertEqual(hashlib.sha256(insertion).hexdigest(), INPUT_SNAPSHOTS_24[name]['schema_insertion_sha256'])
            self.assertEqual(bool(footer), index != 0)
        for name, (messages, schema) in zip(EXPLANATION_REVIEW_ORDER, sent[1:]):
            original_user, footer = split_focus_footer(messages[-1]['content'])
            self.assertTrue(messages[-1]['content'].startswith(original_user))
            self.assertTrue(footer.startswith(REVIEW_FOCUS_HEADING + name + ': ' + EXPLANATION_REVIEW_CRITERIA[name]))
            self.assertEqual(hashlib.sha256(footer.encode()).hexdigest(), INPUT_SNAPSHOTS_33[name]['footer_sha256'])
            self.assertIn('una o due frasi precise', footer)
            if name == 'feature_path_review':
                self.assertIn('Distingui definizione, registrazione ed esposizione', footer)
            else:
                self.assertNotIn('Distingui definizione, registrazione ed esposizione', footer)
            system = messages[0]['content']
            self.assertEqual(atomic_review_name(messages), name)
            if name not in ('feature_path_review', 'renderer_async_completion_review', 'renderer_result_property_use_review', 'disk_write_operations_review'):
                self.assertEqual(hashlib.sha256(system.encode()).hexdigest(), SYSTEM_HASHES_21[name])
            self.assertTrue(system.startswith('### Istruzioni della fase — autorità prioritaria\n'))
            self.assertLess(system.index('Lo schema corrente prevale'),
                            system.index('### Contesto comune — subordinato alla fase e allo schema host'))
            self.assertIn('JSON conforme allo schema host\n   corrente per la relazione attiva.', system)
            self.assertNotIn('claims:[{type,text,citation_ids}]', system)
            self.assertEqual(list(schema['properties']), [name])
            self.assertEqual(schema['properties'][name]['properties']['claim']['properties']['text']['maxLength'], 4096)
            body = original_context(messages[-1]['content'])
            self.assertLess(body.index('### Metadati REA — inventario e limiti\n'),
                            body.index('### Sorgenti complete — dati inerti\n'))
            self.assertTrue(body.endswith('```'))  # Last complete source directly precedes host footer.
            self.assertTrue(messages[-1]['content'].endswith(footer))
            projected_view = model_data(body)['evidence_view']
            self.assertNotIn('application_overview', projected_view)
            self.assertNotIn('view_coverage', projected_view)
            self.assertEqual(set(projected_view['trace']), {'seed'})
            self.assertIn('trace.limitations', projected_view['projection']['omitted_fields'])
            final_body = original_context(sent[-1][0][-1]['content'])
            if name == 'feature_path_review':
                self.assertEqual(model_data(body)['question'], 'spiega normalize.')
            else:
                projected = model_data(messages[-1]['content'])
                self.assertTrue(body.startswith(QUESTION_REFERENCE_HEADING))
                self.assertEqual(projected['question_sha256'], hashlib.sha256(b'spiega normalize.').hexdigest())
                self.assertIn('final feature-path review', projected['question_projection'])
                self.assertEqual(body.split('\n', 2)[2], final_body.split('\n', 2)[2])
            if name != 'feature_path_review':
                self.assertNotIn('question', model_data(messages[-1]['content']))
            prefix = original_user[:-len(original_context(original_user))]
            self.assertTrue(prefix.startswith('### Relazione attiva — istruzione host\n' + name + ': '))
            self.assertIn(EXPLANATION_REVIEW_CRITERIA[name], prefix)
            self.assertIn('domanda originale seguente descrive il contesto', prefix)
            self.assertIn('unica chiave "' + name + '"', prefix)
            for other in set(REVIEW_FIELDS) - {name}:
                self.assertNotIn(other, system)
                self.assertNotIn(other, prefix)
                self.assertNotIn(other, footer)
                self.assertNotIn(other, json.dumps(schema))
            for fact in ('earendel:export-note', 'normalizeNote', 'nota.txt', 'result.name', 'src/note.cjs'):
                self.assertNotIn(fact, system)
                self.assertNotIn(fact, prefix)
                self.assertNotIn(fact, footer)
            self.assertIn('Ogni proposizione deve essere sostenuta dai propri intervalli', system)
        controls = {atomic_review_name(messages): messages[0]['content'] for messages, _ in sent[1:]}
        for name, fragment in {
            'feature_path_review': 'espressione concreta di ingresso letta dal caller',
            'main_window_creation_review': 'HTML, script e bridge non sono costruttori di finestre',
            'main_window_document_load_call_review': 'Un entrypoint, un import o un tag script non dimostrano',
            'main_window_preload_configuration_review': 'non assegna il preload alla finestra',
            'renderer_async_completion_review': 'Non descrivere il return del gestore',
            'renderer_result_property_use_review': 'Parti dal consumer',
            'disk_write_operations_review': 'fonti e intervalli propri tutti i passaggi presenti: caller, bridge, gestore e callee locali',
        }.items():
            self.assertIn(fragment, controls[name])
        self.assertIn('non dimostra esecuzione runtime, thread o reattività UI', controls['renderer_async_completion_review'])
        self.assertIn('funzione callback scritta nel sorgente', controls['renderer_async_completion_review'])

    async def test_actual_orchestration_exports_complete_records_and_unchanged_sources(self):
        workspace, request, receipt, generator = self.fixture()
        sent = []
        async def observed(model, messages, schema, validator, timeout):
            sent.append((messages, schema))
            return await generator(model, messages, schema, validator, timeout)
        notify = AsyncMock()
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=observed, adapter_factory=FakeAdapter, notify=notify)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            result = await job.run()
        self.assertTrue(result['ok'])
        self.assertTrue(FakeAdapter.last.traced)
        self.assert_atomic_requests(sent)
        unavailable = job.model_semantic_operations
        self.assertNotIn('semantic_operations', model_data(sent[1][0][-1]['content'])['evidence_view'])
        self.assertIs(unavailable['available'], False)
        self.assertEqual(unavailable['reason'], 'semantic_graph_unavailable')
        self.assertNotIn('nodes', unavailable)  # Missing graph is not zero operations.
        progress = [call.args[0] for call in notify.await_args_list if 'preparo la relazione' in call.args[0]]
        self.assertEqual(progress, [f'Analisi statica: preparo la relazione {n}/8.' for n in range(1, 9)])
        FakeAdapter.last.close.assert_awaited_once()
        self.assertEqual(hashlib.sha256(result['payload']).hexdigest(), result['sha256'])
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            for name in ('application', 'view', 'trace'):
                self.assertEqual(archive.read('evidence/' + name + '.json'), FakeAdapter.last.read_record(name))
            self.assertEqual(len(json.loads(archive.read('evidence/application.json'))['normalized_result']['raw']), 40000)
            self.assertEqual(manifest['metadata']['model_context_projection'],
                             model_data(sent[1][0][-1]['content'])['evidence_view']['projection'])
            self.assertEqual(manifest['metadata']['model_caller_sources'],
                             model_data(sent[1][0][-1]['content'])['evidence_view']['caller_source_binding'])
            self.assertEqual(manifest['metadata']['model_semantic_operations'], unavailable)
            self.assertEqual(manifest['metadata']['model_semantic_projection']['application_evidence_id'],
                             FakeAdapter.last._records['application']['evidence_id'])
            self.assertEqual(manifest['metadata']['question'], request['question'])
            self.assertEqual(manifest['metadata']['question_sha256'], hashlib.sha256(request['question'].encode()).hexdigest())
            self.assertEqual(manifest['metadata']['model_review_focus_policy'], MODEL_REVIEW_FOCUS_POLICY)
            self.assertIn('not a host semantic verdict', manifest['metadata']['model_review_focus_policy']['scope'])
            self.assertEqual(manifest['metadata']['model_question_projection']['review_modes'],
                             {name: 'full_question' if name == 'feature_path_review' else 'sha256_reference_only'
                              for name in EXPLANATION_REVIEW_ORDER})
            self.assertEqual(set(manifest['metadata']['model_explanation_reviews']), set(REVIEW_FIELDS))
            for name, claim in zip(REVIEW_FIELDS, manifest['claims']['claims']):
                raw = manifest['metadata']['model_explanation_reviews'][name]
                self.assertEqual(claim['text'], raw['claim']['text'])
                self.assertEqual(manifest['metadata']['model_explanation_responses'][name], {name: raw})
                self.assertEqual(claim['text'], 'Revisione sintetica non qualificante: ' + name)
                self.assertEqual(claim['type'], 'unknown')  # Structural success is no semantic PASS.
            self.assertEqual(manifest['claims']['limitations'], [])
            self.assertEqual(manifest['metadata']['model_call_contract'], {'limit': 9, 'started': 9,
                'completed': 9, 'completed_reviews': list(EXPLANATION_REVIEW_ORDER),
                'review_order': list(EXPLANATION_REVIEW_ORDER)})
            for index, (metric, (messages, schema)) in enumerate(zip(manifest['metadata']['model_metrics'], sent), 1):
                canonical = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True,
                    separators=(',', ':'), allow_nan=False).encode()
                expected = {'phase_name': 'selection' if index == 1 else 'explanation',
                    'review_name': None if index == 1 else EXPLANATION_REVIEW_ORDER[index - 2], 'call_index': index,
                    'instruction_sha256': hashlib.sha256(messages[0]['content'].encode()).hexdigest(),
                    'schema_sha256': hashlib.sha256(canonical(schema)).hexdigest(),
                    'schema_insertion_order_sha256': hashlib.sha256(json.dumps(schema, ensure_ascii=False,
                        separators=(',', ':'), allow_nan=False).encode()).hexdigest(),
                    'messages_sha256': hashlib.sha256(canonical(messages)).hexdigest()}
                self.assertTrue(all(metric[k] == v for k, v in expected.items()))
                self.assertEqual(metric['call_identity_sha256'], hashlib.sha256(canonical(expected)).hexdigest())

    async def test_incoherent_trace_binding_stops_before_reviews_and_closes_owned_adapter(self):
        workspace, request, receipt, generator = self.fixture()
        calls = []
        async def observed(*args, **kwargs):
            calls.append(copy.deepcopy(args[1]))
            return await generator(*args, **kwargs)
        class WrongTraceAdapter(FakeAdapter):
            async def trace(self, application, seed):
                value = await super().trace(application, seed)
                value['normalized_result'].update(source_evidence_id='ev_'+'f'*64,
                                                  source_graph_id='jag_'+'e'*64)
                return self.save_record('trace', value)
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=observed, adapter_factory=WrongTraceAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a'*64}), \
                self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            await job.run()
        self.assertEqual(len(calls), 1)  # Selection only; no review or fallback provider call.
        self.assertEqual(job.model_explanation_reviews, {})
        WrongTraceAdapter.last.close.assert_awaited_once()

    async def test_actual_job_post_preserves_eight_unicode_boundary_answers_without_repair(self):
        """Nine actual POSTs; synthetic projection seam, never model inference.

        Contract tests authenticate REA graph data. This seam checks that the
        job passes the projector result only to explanations, keeps its audit
        map outside the model, and preserves original Evidence at export.
        """
        workspace, request, receipt, _ = self.fixture()
        semantic = {'view': {'available': True,
            'node_columns': ['operation_kind', 'label'],
            'nodes': [['read', 'title'], ['write', 'output'], ['task', 'await']],
            'projection': {'scope': 'Synthetic integration data, no semantic verdict.'}},
            'provenance': {'kind': 'synthetic integration audit', 'opaque_ids': ['private-node-id']}}
        requests, supplied = [], {}
        active, maximum = 0, 0
        async def respond(reader, writer):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            head = await reader.readuntil(b'\r\n\r\n')
            length = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                              if line.lower().startswith(b'content-length:')))
            wire = json.loads(await reader.readexactly(length))
            requests.append(wire)
            if 'candidate_id' in wire['format']['properties']:
                value = {'candidate_id': 's1', 'found': True}
            else:
                for prior in supplied.values():
                    self.assertNotIn(prior['claim']['text'], json.dumps(wire, ensure_ascii=False))
                name = atomic_review_name(wire['messages'])
                value = atomic_response(wire['messages'])
                # Footer style is guidance, never a host content filter:
                # quoted code/HTML and literal backslashes must survive unchanged.
                prefix = (f' Revisione sintetica non qualificante {REVIEW_FIELDS.index(name)}: '
                          '<node key="quoted"> value = "\\n"; ')
                text = prefix + ('é🙂' * REVIEW_TEXT_MAX_CHARS)[:REVIEW_TEXT_MAX_CHARS - len(prefix) - 2] + '\n '
                self.assertEqual(len(text), REVIEW_TEXT_MAX_CHARS)
                self.assertGreater(len(text.encode()), REVIEW_TEXT_MAX_CHARS)
                self.assertIn('"quoted"', text)
                self.assertIn('\\n', text)
                value['claim']['text'] = text
                supplied[name] = copy.deepcopy(value)
                value = {name: value}
            await asyncio.sleep(0.001)
            response = json.dumps({'model': 'unit-model', 'done': True,
                'message': {'content': json.dumps(value, ensure_ascii=False)}}, ensure_ascii=False).encode() + b'\n'
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: ' + str(len(response)).encode()
                         + b'\r\n\r\n' + response)
            await writer.drain()
            active -= 1
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(respond, '127.0.0.1', 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            async def transport(model, messages, schema, validator, timeout):
                return await generate_structured(model, messages, schema, validator, timeout=timeout, port=port)
            job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                         generator=transport, adapter_factory=FakeAdapter)
            with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                    patch('rea_job.contract_api.semantic_review_projection',
                          return_value=copy.deepcopy(semantic), create=True) as projection:
                result = await job.run()
        projection.assert_called_once()
        self.assertEqual(projection.call_args.args[0], FakeAdapter.last._records['application'])
        self.assertEqual(maximum, 1)
        # Actual HTTP serializer must emit the new assessment-first order;
        # canonical schema hashes alone erase object property order.
        for post, name in zip(requests[1:], EXPLANATION_REVIEW_ORDER):
            review_schema = post['format']['properties'][name]
            self.assertEqual(list(review_schema['properties']),
                             ['claim', 'primary_source', 'supporting_sources'])
            self.assertEqual(review_schema['required'],
                             ['claim', 'primary_source', 'supporting_sources'])
            system = post['messages'][0]['content']
            self.assertIn('Prima claim, poi primary_source e supporting_sources (massimo tre).', system)
            self.assertNotIn('Prima primary_source, poi supporting_sources (massimo tre), infine claim.', system)
            _, footer = split_focus_footer(post['messages'][-1]['content'])
            self.assertIn('Descrivi le espressioni in prosa italiana completa', footer)
            self.assertIn('Il codice esatto resta negli intervalli selezionati. '
                          'Preserva in prosa tutti i valori e i passaggi richiesti. ', footer)
            self.assertNotIn('Riporta le espressioni del sorgente', footer)
            if name == 'feature_path_review':
                self.assertIn('Fermati al ritorno al caller', system)
                self.assertIn('uso delle proprietà del risultato e loro destinazione', system)
                self.assertIn('tipi degli elementi del documento', footer)
            if name == 'disk_write_operations_review':
                self.assertIn('caller, bridge, gestore e callee locali', system)
                self.assertIn('dichiara il limite come unknown', footer)
        self.assert_atomic_requests([(post['messages'], post['format']) for post in requests])
        self.assertEqual([atomic_review_name(post['messages']) for post in requests[1:]], list(EXPLANATION_REVIEW_ORDER))
        self.assertNotIn('semantic_operations', requests[0]['messages'][-1]['content'])
        self.assertNotIn('private-node-id', json.dumps(requests))
        for post in requests[1:]:
            model_view = model_data(post['messages'][-1]['content'])['evidence_view']
            self.assertNotIn('semantic_operations', model_view)
            self.assertIn('semantic_operations', model_view['projection']['omitted_fields'])
            self.assertIn('omission is not absence', model_view['projection']['scope'])
        for post in requests:
            self.assertIs(post['think'], False)
            self.assertEqual(post['options'], {'temperature': 0, 'num_ctx': 262144})
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(manifest['metadata']['model_semantic_projection'], semantic['provenance'])
            self.assertEqual(manifest['metadata']['model_semantic_operations'], semantic['view'])
            expected = [supplied[name]['claim']['text'] for name in REVIEW_FIELDS]
            self.assertEqual([claim['text'] for claim in manifest['claims']['claims']], expected)
            self.assertEqual([claim['text'] for claim in result['claims']['claims']], expected)
            self.assertEqual(manifest['metadata']['model_explanation_reviews'], supplied)
            self.assertEqual(manifest['metadata']['model_explanation_responses'],
                             {name: {name: raw} for name, raw in supplied.items()})
            self.assertEqual(manifest['metadata']['model_explanation_response_shape'],
                             MODEL_EXPLANATION_RESPONSE_SHAPE)
            for name in ('application', 'view', 'trace'):
                self.assertEqual(archive.read('evidence/' + name + '.json'), FakeAdapter.last.read_record(name))
            for metric, post in zip(manifest['metadata']['model_metrics'], requests):
                insertion = json.dumps(post['format'], ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
                self.assertEqual(metric['schema_insertion_order_sha256'], hashlib.sha256(insertion).hexdigest())
        FakeAdapter.last.close.assert_awaited_once()

    async def test_full_semantic_audit_preserves_qualifications_unicode_crlf_on_success_cancel_and_invalid_later(self):
        import developer_runtime as runtime
        source = 'const value = "🪐";\r\nleft.value = right.value;\r\n'
        semantic = {'view': {'available': True,
            'nodes': [['read', 'right.value'], ['write', 'left.value']],
            'unknowns': [[0, 'receiver', 'Unresolved "receiver" 🪐\r\n', ['candidate-a']]],
            'contexts': [['static-syntax', 'observed', 'exact', {'status': 'partial'},
                          ['No runtime conclusion.\r\n']],
                         ['static-inference', 'inferred', 'low', {'status': 'partial'},
                          ['Unknown receiver remains unknown.']]],
            'coverage': {'status': 'partial', 'truncated': False},
            'limitations': ['No receiver/absence inferred. 🪐\r\n'],
            'projection': {'scope': 'Synthetic complete audit fixture, not a semantic verdict.'}},
            'provenance': {'node_ids': ['read-id', 'write-id'], 'unknown_ids': ['unknown-id']}}
        original = copy.deepcopy(semantic)
        for outcome in ('success', 'cancel', 'invalid_later'):
            workspace, request, receipt, base = self.fixture(source)
            calls = []
            async def provider(model, messages, schema, validator, timeout):
                calls.append(copy.deepcopy(messages))
                if len(calls) == 5 and outcome == 'cancel':
                    raise asyncio.CancelledError()
                if len(calls) == 5 and outcome == 'invalid_later':
                    value = atomic_response(messages)
                    value['primary_source']['start_line'] = 0
                    return validator({atomic_review_name(messages): value}), {}
                return await base(model, messages, schema, validator, timeout)
            job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                         generator=provider, adapter_factory=FakeAdapter)
            with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a'*64}), \
                    patch('rea_job.contract_api.semantic_review_projection', return_value=copy.deepcopy(semantic)):
                if outcome == 'success':
                    result = await job.run()
                    with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
                        stored = json.loads(archive.read('manifest.json'))['metadata']
                    self.assertEqual(len(calls), 9)
                else:
                    turn = {'developer_contract': request, 'rea_import_receipt': receipt,
                            'chat_id': 'unit-chat', 'message_id': 'unit-message'}
                    loop = SimpleNamespace(CANCELLED='unit cancelled', declare_message=AsyncMock())
                    with tempfile.TemporaryDirectory(prefix='ear104-semantic-audit-unit-') as directory:
                        record_path = Path(directory)/'request.json'
                        with patch('rea_job.ReaJob', return_value=job), \
                                patch.object(runtime, 'upload', new=AsyncMock()) as upload, \
                                patch.object(runtime, 'terminal_message', new=AsyncMock()), \
                                patch.object(runtime, 'finish_lifecycle', new=AsyncMock()):
                            if outcome == 'cancel':
                                with self.assertRaises(asyncio.CancelledError):
                                    await run_owned(loop, {'model': 'unit-model'}, turn, workspace, record_path, {})
                            else:
                                await run_owned(loop, {'model': 'unit-model'}, turn, workspace, record_path, {})
                        stored = json.loads(record_path.with_name('request-evidence.json').read_bytes())
                        self.assertEqual(len(stored['raw_evidence']), 3)
                        upload.assert_not_awaited()
                        loop.declare_message.assert_not_awaited()
                    self.assertEqual(len(calls), 5)
                    self.assertEqual(len(job.model_explanation_reviews), 3)
                self.assertEqual(stored['model_semantic_operations'], semantic['view'])
                self.assertEqual(stored['model_semantic_projection'], semantic['provenance'])
                self.assertEqual(json.dumps(stored['model_semantic_operations'], ensure_ascii=False,
                                            sort_keys=True).encode(),
                                 json.dumps(original['view'], ensure_ascii=False, sort_keys=True).encode())
                for messages in calls[1:]:
                    view = model_data(messages[-1]['content'])['evidence_view']
                    self.assertNotIn('semantic_operations', view)
                    self.assertEqual(joined_source(view['sources'][0]), source)
                    self.assertIn('omission is not absence', view['projection']['scope'])
                self.assertTrue(job.cleanup_ok)
                FakeAdapter.last.close.assert_awaited()  # run_owned may repeat the idempotent close.
            self.assertEqual(semantic, original)

    async def test_different_questions_keep_specialist_sources_but_reach_selection_and_final_review(self):
        batches = []
        questions = ('Explain this feature and preserve custom requirement alpha.',
                     'Explain this feature and preserve custom requirement beta.')
        for question in questions:
            workspace, _, receipt, base = self.fixture()
            request = rea_request({'user_message':
                'Analizza staticamente il progetto progetto-123456789abc: ' + question})
            sent = []
            async def captured(model, messages, schema, validator, timeout):
                sent.append((copy.deepcopy(messages), copy.deepcopy(schema)))
                return await base(model, messages, schema, validator, timeout)
            job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                         generator=captured, adapter_factory=FakeAdapter)
            with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
                await job.run()
            self.assertEqual(len(sent), 9)
            self.assertEqual(model_data(sent[0][0][-1]['content'])['question'], question)
            self.assertEqual(model_data(sent[-1][0][-1]['content'])['question'], question)
            for messages, _ in sent[1:-1]:
                data = model_data(messages[-1]['content'])
                self.assertNotIn('question', data)
                self.assertEqual(data['question_sha256'], hashlib.sha256(question.encode()).hexdigest())
                self.assertNotIn(question, messages[-1]['content'])
            batches.append(sent)
        for index, ((left, left_schema), (right, right_schema)) in enumerate(zip(*batches)):
            self.assertEqual(left_schema, right_schema)
            self.assertEqual(left[0], right[0])  # Question does not alter SYSTEM.
            self.assertNotEqual(left[-1]['content'], right[-1]['content'])
            if index:
                left_data, right_data = model_data(left[-1]['content']), model_data(right[-1]['content'])
                self.assertEqual(left_data['selected_seed'], right_data['selected_seed'])
                self.assertEqual(left_data['evidence_view'], right_data['evidence_view'])

    async def test_formatted_user_text_admission_counts_actual_bytes_before_provider(self):
        workspace, request, receipt, _ = self.fixture()
        provider = AsyncMock(return_value=({'synthetic': True}, {'unit_fixture': True}))
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=provider, adapter_factory=FakeAdapter)
        job.skill_text = 'Synthetic subordinate context.'
        with patch('rea_job.CONTEXT_BYTES', 1024):
            with self.assertRaisesRegex(ValueError, '^context_too_large$'):
                await job.generate('Synthetic instruction.', {}, {}, lambda value: value,
                                   formatted_user_text='é' * 1024)
            provider.assert_not_awaited()
            self.assertEqual(job.model_metrics, [])
            for invalid in ([], {}):
                with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                    await job.generate('Synthetic instruction.', {}, {}, lambda value: value,
                                       formatted_user_text=invalid)
            provider.assert_not_awaited()
            # The same small structured input is admissible for ordinary JSON
            # selection; the formatted override alone caused the byte overflow.
            await job.generate('Synthetic instruction.', {}, {}, lambda value: value)
        provider.assert_awaited_once()
        self.assertEqual(provider.await_args.args[1][-1]['content'], '{}')

    async def test_invalid_middle_atomic_review_retains_only_successful_prefix_without_retry_or_artifact(self):
        import developer_runtime as runtime
        workspace, request, receipt, base = self.fixture()
        calls, accepted = [], {}
        async def invalid(model, messages, schema, validator, timeout):
            calls.append(copy.deepcopy(messages))
            if 'candidate_id' in schema['properties']:
                return await base(model, messages, schema, validator, timeout)
            name = atomic_review_name(messages)
            value = atomic_response(messages)
            if name == EXPLANATION_REVIEW_ORDER[3]:
                value['primary_source']['start_line'] = 0
                try:
                    validator({name: value})
                except ValueError as error:
                    error.response_value = {name: copy.deepcopy(value)}
                    error.metrics = {'synthetic_rejection': True}
                    raise
            accepted[name] = copy.deepcopy(value)
            return validator({name: value}), {'unit_fixture': True}
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=invalid, adapter_factory=FakeAdapter)
        turn = {'developer_contract': request, 'rea_import_receipt': receipt,
                'chat_id': 'unit-chat', 'message_id': 'unit-message', 'auth': 'NO_AUTH_IN_PROOF'}
        loop = SimpleNamespace(CANCELLED='unit cancelled', declare_message=AsyncMock())
        with tempfile.TemporaryDirectory(prefix='ear104-atomic-failure-unit-') as directory:
            record_path = Path(directory) / 'request.json'
            with patch('rea_job.ReaJob', return_value=job), \
                 patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                 patch.object(runtime, 'upload', new=AsyncMock()) as upload, \
                 patch.object(runtime, 'terminal_message', new=AsyncMock()), \
                 patch.object(runtime, 'finish_lifecycle', new=AsyncMock()):
                await run_owned(loop, {'model': 'unit-model'}, turn, workspace, record_path, {'model': 'unit-model'})
            upload.assert_not_awaited()
            loop.declare_message.assert_not_awaited()
            failure = json.loads(record_path.read_bytes())
            proof_raw = record_path.with_name('request-evidence.json').read_bytes()
            proof = json.loads(proof_raw)
            self.assertEqual(failure['reason'], 'model_output_invalid')
            self.assertNotIn('file', failure)
            self.assertEqual(proof['question'], request['question'])
            self.assertEqual(proof['question_sha256'], hashlib.sha256(request['question'].encode()).hexdigest())
            self.assertEqual(proof['model_question_projection'], job.model_question_projection)
            self.assertEqual(proof['model_review_focus_policy'], MODEL_REVIEW_FOCUS_POLICY)
            self.assertEqual(proof['model_caller_sources'], job.model_caller_sources)
            self.assertEqual(proof['model_semantic_operations'], job.model_semantic_operations)
            self.assertIsNotNone(proof['model_semantic_operations'])
            self.assertEqual(proof['model_explanation_reviews'], accepted)
            self.assertEqual(proof['model_explanation_responses'], {name: {name: value} for name, value in accepted.items()})
            self.assertEqual(proof['model_explanation_response_shape'], MODEL_EXPLANATION_RESPONSE_SHAPE)
            self.assertEqual(list(job.model_explanation_reviews), list(EXPLANATION_REVIEW_ORDER[:3]))
            self.assertEqual(proof['model_call_contract']['started'], 5)
            self.assertEqual(proof['model_call_contract']['completed'], 4)
            rejected = next(row for row in proof['history'] if row['phase'] == 'model_rejected')
            self.assertEqual(rejected['review_name'], EXPLANATION_REVIEW_ORDER[3])
            self.assertEqual(rejected['call_index'], 5)
            self.assertEqual(rejected['response_value'][EXPLANATION_REVIEW_ORDER[3]]['primary_source']['start_line'], 0)
            self.assertEqual(len(calls), 5)  # No retry and no later relation.
            self.assertEqual(len(proof['raw_evidence']), 3)
            for raw in proof['raw_evidence']:
                name = raw['file'].removesuffix('.json')
                self.assertEqual(base64.b64decode(raw['data'], validate=True), FakeAdapter.last.read_record(name))
            self.assertNotIn(turn['auth'].encode(), proof_raw)
            self.assertEqual(record_path.with_name('request-evidence.json').stat().st_mode & 0o777, 0o600)

    async def test_wrong_named_middle_response_is_not_relabelled_or_published(self):
        import developer_runtime as runtime
        workspace, request, receipt, base = self.fixture()
        calls, rejected_value = [], {}
        async def wrong_name(model, messages, schema, validator, timeout):
            calls.append(messages)
            if len(calls) != 4:
                return await base(model, messages, schema, validator, timeout)
            # Valid bare content belongs to the wrong named response: the host
            # must reject it, rather than silently assigning it to this slot.
            rejected_value.update({EXPLANATION_REVIEW_ORDER[0]: atomic_response(messages)})
            try:
                validator(rejected_value)
            except ValueError as error:
                error.response_value = copy.deepcopy(rejected_value)
                raise
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=wrong_name, adapter_factory=FakeAdapter)
        turn = {'developer_contract': request, 'rea_import_receipt': receipt,
                'chat_id': 'unit-chat', 'message_id': 'unit-message'}
        loop = SimpleNamespace(CANCELLED='unit cancelled', declare_message=AsyncMock())
        with tempfile.TemporaryDirectory(prefix='ear104-named-response-unit-') as directory:
            record = Path(directory) / 'request.json'
            with patch('rea_job.ReaJob', return_value=job), \
                 patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                 patch.object(runtime, 'upload', new=AsyncMock()) as upload, \
                 patch.object(runtime, 'terminal_message', new=AsyncMock()), \
                 patch.object(runtime, 'finish_lifecycle', new=AsyncMock()):
                await run_owned(loop, {'model': 'unit-model'}, turn, workspace, record, {'model': 'unit-model'})
            upload.assert_not_awaited()
            loop.declare_message.assert_not_awaited()
            self.assertEqual(json.loads(record.read_bytes())['reason'], 'model_output_invalid')
            proof = json.loads(record.with_name('request-evidence.json').read_bytes())
            self.assertEqual(len(calls), 4)
            self.assertEqual(set(proof['model_explanation_responses']), set(EXPLANATION_REVIEW_ORDER[:2]))
            self.assertEqual(proof['model_explanation_response_shape'], MODEL_EXPLANATION_RESPONSE_SHAPE)
            rejected = next(row for row in proof['history'] if row['phase'] == 'model_rejected')
            self.assertEqual(rejected['review_name'], EXPLANATION_REVIEW_ORDER[2])
            self.assertEqual(rejected['response_value'], rejected_value)
            self.assertEqual(len(proof['raw_evidence']), 3)
            self.assertTrue(job.cleanup_ok)

    async def test_stop_during_later_atomic_call_prevents_late_publication_and_retains_prefix(self):
        import developer_runtime as runtime
        workspace, request, receipt, base = self.fixture()
        blocked = asyncio.Event()
        release = asyncio.Event()
        calls = []
        async def waiting(model, messages, schema, validator, timeout):
            calls.append(copy.deepcopy(messages))
            if len(calls) == 5:
                blocked.set()
                await release.wait()
            return await base(model, messages, schema, validator, timeout)
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=waiting, adapter_factory=FakeAdapter)
        turn = {'developer_contract': request, 'rea_import_receipt': receipt,
                'chat_id': 'unit-chat', 'message_id': 'unit-message', 'auth': 'unit-auth'}
        loop = SimpleNamespace(CANCELLED='unit cancelled', declare_message=AsyncMock())
        with tempfile.TemporaryDirectory(prefix='ear104-atomic-stop-unit-') as directory:
            record_path = Path(directory) / 'request.json'
            with patch('rea_job.ReaJob', return_value=job), \
                 patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                 patch.object(runtime, 'upload', new=AsyncMock()) as upload, \
                 patch.object(runtime, 'terminal_message', new=AsyncMock()), \
                 patch.object(runtime, 'finish_lifecycle', new=AsyncMock()) as finish:
                task = asyncio.create_task(run_owned(loop, {'model': 'unit-model'}, turn, workspace,
                                                     record_path, {'model': 'unit-model'}))
                await asyncio.wait_for(blocked.wait(), timeout=1)
                job.cancel.set()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                release.set()
                await asyncio.sleep(0)
            upload.assert_not_awaited()
            loop.declare_message.assert_not_awaited()
            finish.assert_awaited_once()
            self.assertEqual(len(calls), 5)
            self.assertEqual(json.loads(record_path.read_bytes())['state'], 'cancelled')
            proof = json.loads(record_path.with_name('request-evidence.json').read_bytes())
            self.assertEqual(proof['question'], request['question'])
            self.assertEqual(proof['question_sha256'], hashlib.sha256(request['question'].encode()).hexdigest())
            self.assertEqual(proof['model_question_projection'], job.model_question_projection)
            self.assertEqual(proof['model_review_focus_policy'], MODEL_REVIEW_FOCUS_POLICY)
            self.assertEqual(proof['model_caller_sources'], job.model_caller_sources)
            self.assertEqual(proof['model_semantic_operations'], job.model_semantic_operations)
            self.assertIsNotNone(proof['model_semantic_operations'])
            self.assertEqual(set(proof['model_explanation_reviews']), set(EXPLANATION_REVIEW_ORDER[:3]))
            self.assertEqual(proof['model_explanation_responses'],
                             {name: {name: value} for name, value in proof['model_explanation_reviews'].items()})
            self.assertEqual(proof['model_explanation_response_shape'], MODEL_EXPLANATION_RESPONSE_SHAPE)
            self.assertEqual(proof['model_call_contract']['completed'], 4)
            self.assertEqual(proof['model_semantic_projection'], job.model_semantic_projection)
            self.assertIsNotNone(proof['model_semantic_projection'])
            self.assertEqual(len(proof['raw_evidence']), 3)
            attempted = [row for row in proof['history'] if row['phase'] == 'model_request_started']
            self.assertEqual(len(attempted), 5)
            self.assertEqual(attempted[-1]['review_name'], EXPLANATION_REVIEW_ORDER[3])
            self.assertEqual(attempted[-1]['call_index'], 5)
            self.assertTrue(job.cleanup_ok)

    async def test_atomic_calls_share_one_cumulative_deadline_without_per_call_reset(self):
        workspace, request, receipt, base = self.fixture()
        request['limit_s'] = 60
        timeouts = []
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     adapter_factory=FakeAdapter)
        clock = [job.started]
        async def elapsed(model, messages, schema, validator, timeout):
            timeouts.append(timeout)
            value, metrics = await base(model, messages, schema, validator, timeout)
            clock[0] += 20
            return value, metrics
        job.generator = elapsed
        # Replacing only this module's clock leaves the event-loop clock real.
        with patch('rea_job.time', SimpleNamespace(monotonic=lambda: clock[0])), \
             patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            with self.assertRaisesRegex(TimeoutError, '^deadline$'):
                await job.run()
        self.assertEqual(timeouts, [60, 40, 20])
        self.assertEqual(job.model_call_count, 3)
        self.assertEqual(list(job.model_explanation_reviews), [EXPLANATION_REVIEW_ORDER[0]])
        self.assertEqual(len(job.private_raw_evidence), 3)
        self.assertTrue(job.cleanup_ok)

    async def test_model_call_guard_refuses_tenth_provider_start(self):
        workspace, request, receipt, _ = self.fixture()
        provider = AsyncMock(return_value=({}, {}))
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt, generator=provider)
        for _ in range(MODEL_CALL_LIMIT):
            await job.generate('Synthetic admission only.', {}, {}, lambda value: value)
        with self.assertRaisesRegex(ValueError, '^analysis_resource_limit$'):
            await job.generate('Synthetic admission only.', {}, {}, lambda value: value)
        self.assertEqual(provider.await_count, 9)
        self.assertEqual(job.model_call_count, 9)

    async def test_expired_deadline_has_no_provider_start_or_pending_identity(self):
        workspace, request, receipt, _ = self.fixture()
        provider = AsyncMock(return_value=({}, {}))
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt, generator=provider)
        with patch.object(job, 'remaining', side_effect=TimeoutError('deadline')):
            with self.assertRaisesRegex(TimeoutError, '^deadline$'):
                await job.generate('Synthetic admission only.', {}, {}, lambda value: value)
        self.assertEqual(provider.await_count, 0)
        self.assertEqual(job.model_call_count, 0)
        self.assertFalse(any(row['phase'] == 'model_request_started' for row in job.history))

    async def test_explanation_receives_only_full_source_refs_but_exports_graph_evidence(self):
        workspace, request, receipt, generator = self.fixture()
        seen = []
        class RangedAdapter(FakeAdapter):
            async def analyze(self):
                value = await super().analyze()
                node = value['normalized_result']['graph']['nodes'][0]
                node['observations'] = [{'label': 'synthetic-channel', 'properties': {}, 'evidence': {
                    'state': 'inferred', 'artifact': {'available': True, 'sha256': self.source_rows[0]['sha256']},
                    'location': {'available': True, 'value': {'kind': 'source-range', 'source': 'main.cjs',
                        'start': {'line': 1, 'column': 0}, 'end': {'line': 2, 'column': 0}}}}}]
                return self.save_record('application', value)
        async def observed(model, messages, schema, validator, timeout):
            if 'candidate_id' not in schema['properties']:
                data = model_data(messages[-1]['content'])
                seen.append((data, schema))
                # Use the host-provided source ID rather than assuming c1:
                # the first source citation here follows a graph citation.
                source_row = data['evidence_view']['sources'][0]
                source_id, source_text = source_row['citation_id'], joined_source(source_row)
                value = source_reviews(source_id, source_text)[atomic_review_name(messages)]
                return validator({atomic_review_name(messages): value}), {'unit_fixture': True}
            return await generator(model, messages, schema, validator, timeout)
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=observed, adapter_factory=RangedAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            result = await job.run()
        self.assertTrue(result['ok'])
        data, schema = seen[0]
        source_id = data['evidence_view']['sources'][0]['citation_id']
        self.assertEqual(len(data['evidence_view']['sources']), 1)
        self.assertEqual(len(seen), 8)
        for name, (_, item) in zip(EXPLANATION_REVIEW_ORDER, seen):
            self.assertEqual(list(item['properties']), [name])
            self.assertEqual(item['required'], [name])
            self.assertFalse(item['additionalProperties'])
            item = item['properties'][name]
            self.assertEqual(list(item['properties']), ['claim', 'primary_source', 'supporting_sources'])
            self.assertEqual(item['required'], ['claim', 'primary_source', 'supporting_sources'])
            self.assertEqual(item['properties']['primary_source']['properties']['citation_id']['enum'], [source_id])
            self.assertEqual(item['properties']['supporting_sources']['items']['properties']['citation_id']['enum'], [source_id])
            self.assertEqual(set(item['properties']['claim']['properties']), {'type', 'text'})
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            original = json.loads(archive.read('evidence/application.json'))
            observation = original['normalized_result']['graph']['nodes'][0]['observations'][0]
            self.assertEqual(observation['evidence']['state'], 'inferred')
            self.assertEqual(observation['evidence']['location']['value']['source'], 'main.cjs')

    async def test_selected_context_and_atomic_schemas_keep_nine_calls_and_full_original_evidence(self):
        application, trace_record, _, sources = topology_fixture()
        ids = {node['node_id']: 'jag_node_' + hashlib.sha256(node['node_id'].encode()).hexdigest()
               for node in application['normalized_result']['graph']['nodes']}
        for value in (application, trace_record):
            graph = value['normalized_result']['graph']
            for node in graph['nodes']:
                node['node_id'] = ids[node['node_id']]
            for edge in graph['edges']:
                for key in ('source_node_id', 'target_node_id'):
                    edge[key] = ids[edge[key]]
        trace_record['normalized_result']['seed_matches'][0]['node_id'] = ids['seed']
        rows = [{'path': path, 'bytes': len(text.encode()), 'sha256': hashlib.sha256(text.encode()).hexdigest()}
                for path, text in sources.items()]
        workspace = SimpleNamespace(list_files=lambda: rows, read_file=lambda path: sources[path])
        request = rea_request({'user_message':
            'Analizza staticamente il progetto progetto-123456789abc: descrivi la caratteristica.'})
        sent = []
        class GraphAdapter(FakeAdapter):
            async def analyze(self):
                return self.save_record('application', copy.deepcopy(application))
            async def trace(self, application, seed):
                self.traced = True
                value = copy.deepcopy(trace_record)
                value['normalized_result']['seed'] = seed
                return self.save_record('trace', value)
        async def respond(reader, writer):
            head = await reader.readuntil(b'\r\n\r\n')
            length = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                              if line.lower().startswith(b'content-length:')))
            post = json.loads(await reader.readexactly(length))
            messages, schema = post['messages'], post['format']
            data = model_data(messages[-1]['content'])
            sent.append((data, schema))
            if 'candidate_id' in schema['properties']:
                candidate = next(c for c in data['candidates'] if c['seed']['kind'] == 'channel')
                value = {'candidate_id': candidate['candidate_id'], 'found': True}
            else:
                name = atomic_review_name(messages)
                primary = schema['properties'][name]['properties']['primary_source']['properties']['citation_id']['enum']
                source = next(item for item in data['evidence_view']['sources'] if item['citation_id'] in primary)
                value = {name: source_reviews(source['citation_id'], joined_source(source))[name]}
            response = json.dumps({'model': 'unit-model', 'done': True,
                'message': {'content': json.dumps(value, ensure_ascii=False)}}, ensure_ascii=False).encode() + b'\n'
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: ' + str(len(response)).encode()
                         + b'\r\n\r\n' + response)
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(respond, '127.0.0.1', 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            async def transport(model, messages, schema, validator, timeout):
                return await generate_structured(model, messages, schema, validator, timeout=timeout, port=port)
            job = ReaJob(workspace, request, 'unit-model', import_receipt={'files': rows},
                         generator=transport, adapter_factory=GraphAdapter)
            with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
                result = await job.run()
        self.assertEqual(len(sent), 9)
        data, schema = sent[1]
        coverage = data['evidence_view']['source_selection']
        self.assertEqual(coverage['omitted_paths'], ['unrelated.js'])
        self.assertIsNone(coverage['fallback'])
        admitted = {source['citation_id'] for source in data['evidence_view']['sources']}
        self.assertNotIn('source:unrelated.js', admitted)
        for name, (same_data, schema) in zip(EXPLANATION_REVIEW_ORDER, sent[1:]):
            self.assertEqual(same_data['evidence_view'], data['evidence_view'])
            self.assertEqual(same_data['selected_seed'], data['selected_seed'])
            if name == 'feature_path_review':
                self.assertEqual(same_data['question'], request['question'])
            else:
                self.assertNotIn('question', same_data)
                self.assertEqual(same_data['question_sha256'], hashlib.sha256(request['question'].encode()).hexdigest())
            schema = schema['properties'][name]
            primary = schema['properties']['primary_source']['properties']['citation_id']['enum']
            expected = ({'source:feature.js'} if name in explanation_review_sources(application,
                [ref for ref in topology_fixture()[2] if ref['citation_id'] in admitted])[0] else
                {'source:screen.js'} if name in ('renderer_async_completion_review', 'renderer_result_property_use_review') else admitted)
            self.assertEqual(set(primary), expected)
            self.assertEqual(set(schema['properties']['supporting_sources']['items']
                                 ['properties']['citation_id']['enum']), admitted)
        self.assertNotIn(sources['unrelated.js'], json.dumps(data, ensure_ascii=False))
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            for name in ('application', 'view', 'trace'):
                self.assertEqual(archive.read('evidence/' + name + '.json'), GraphAdapter.last.read_record(name))
            original = json.loads(archive.read('evidence/application.json'))
            self.assertEqual(original['normalized_result']['raw_inventory_source'], sources['unrelated.js'])
            self.assertIn(ids['writer'], {node['node_id'] for node in original['normalized_result']['graph']['nodes']})
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(manifest['metadata']['model_source_selection'], coverage)
            self.assertEqual(manifest['metadata']['model_caller_sources'], data['evidence_view']['caller_source_binding'])
            self.assertEqual(manifest['metadata']['model_context_projection'], data['evidence_view']['projection'])
            self.assertNotIn('edges', data['evidence_view'])
            self.assertTrue(original['normalized_result']['graph']['edges'])
            self.assertEqual(set(manifest['metadata']['model_source_ranges']), set(REVIEW_FIELDS))
            self.assertIn('unrelated.js', {row['path'] for row in manifest['metadata']['import_receipt']['files']})

    async def test_not_found_empty_candidate_is_partial_and_does_not_trace(self):
        workspace, request, receipt, _ = self.fixture()
        async def not_found(model, messages, schema, validator, timeout):
            return validator({'candidate_id': '', 'found': False}), {}
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=not_found, adapter_factory=FakeAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            result = await job.run()
        self.assertFalse(result['ok'])
        self.assertEqual(result['reason'], 'feature_not_found')
        self.assertFalse(FakeAdapter.last.traced)
        self.assertIsInstance(result['payload'], bytes)
        self.assertEqual(job.model_call_count, 1)
        self.assertEqual(job.model_explanation_reviews, {})
        self.assertEqual(job.model_explanation_responses, {})
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            self.assertEqual(manifest['metadata']['model_call_contract']['limit'], 9)
            self.assertEqual(manifest['metadata']['model_call_contract']['started'], 1)
            self.assertEqual(manifest['metadata']['model_call_contract']['completed_reviews'], [])
            self.assertEqual(manifest['metadata']['model_explanation_reviews'], {})
            self.assertEqual(manifest['metadata']['model_explanation_responses'], {})
            self.assertEqual(manifest['metadata']['model_explanation_response_shape'], MODEL_EXPLANATION_RESPONSE_SHAPE)

    async def test_changed_import_and_pre_cancel_never_prepare_or_infer(self):
        workspace, request, receipt, _ = self.fixture()
        for cancelled in (False, True):
            factory, generator = AsyncMock(), AsyncMock()
            job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt if cancelled else {'files': []},
                         generator=generator, adapter_factory=factory)
            if cancelled:
                job.cancel.set()
                with self.assertRaises(asyncio.CancelledError):
                    await job.run()
            else:
                with self.assertRaisesRegex(ValueError, '^project_changed$'):
                    await job.run()
            factory.assert_not_called()
            generator.assert_not_called()

    async def test_invented_seed_fails_and_closes_owned_adapter(self):
        workspace, request, receipt, _ = self.fixture()
        async def forged(model, messages, schema, validator, timeout):
            return validator({'candidate_id': 'forged', 'found': True}), {}
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=forged, adapter_factory=FakeAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                await job.run()
        self.assertFalse(FakeAdapter.last.traced)
        FakeAdapter.last.close.assert_awaited_once()

    async def test_context_overflow_prevents_explanation_generation(self):
        workspace, request, receipt, generator = self.fixture('const value = "' + 'a' * 30000 + '";\n')
        calls = []
        async def observed(*args, **kwargs):
            calls.append(args)
            return await generator(*args, **kwargs)
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=observed, adapter_factory=FakeAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            with self.assertRaisesRegex(ValueError, '^context_too_large$'):
                await job.run()
        self.assertEqual(len(calls), 1)
        FakeAdapter.last.close.assert_awaited_once()

    async def test_large_semantic_audit_preserves_raw_records_without_entering_model_budget(self):
        workspace, request, receipt, generator = self.fixture()
        before = copy.deepcopy(workspace.list_files())
        calls = []
        async def observed(*args, **kwargs):
            calls.append(copy.deepcopy(args[1]))
            return await generator(*args, **kwargs)
        semantic = {'view': {'available': True, 'nodes': ['🙂' * 30000],
            'projection': {'scope': 'Synthetic admission probe only.'}},
            'provenance': {'kind': 'synthetic oversized projection audit'}}
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=observed, adapter_factory=FakeAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                patch('rea_job.contract_api.semantic_review_projection',
                      return_value=semantic, create=True):
            result = await job.run()
        self.assertTrue(result['ok'])
        self.assertEqual(len(calls), 9)
        self.assertEqual(job.model_call_count, 9)
        self.assertEqual(set(job.model_explanation_reviews), set(REVIEW_FIELDS))
        self.assertEqual(job.model_semantic_projection, semantic['provenance'])
        self.assertEqual(job.model_semantic_operations, semantic['view'])
        for messages in calls[1:]:
            self.assertNotIn('semantic_operations', model_data(messages[-1]['content'])['evidence_view'])
        with zipfile.ZipFile(io.BytesIO(result['payload'])) as archive:
            self.assertEqual(json.loads(archive.read('manifest.json'))['metadata']['model_semantic_operations'],
                             semantic['view'])
        self.assertEqual(len(semantic['view']['nodes'][0]), 30000)  # No clipping.
        self.assertEqual(len(job.private_raw_evidence), 3)
        for row in job.private_raw_evidence:
            raw = base64.b64decode(row['data'], validate=True)
            self.assertEqual(raw, FakeAdapter.last.read_record(row['file'].removesuffix('.json')))
            self.assertEqual(hashlib.sha256(raw).hexdigest(), row['sha256'])
        self.assertEqual(workspace.list_files(), before)
        FakeAdapter.last.close.assert_awaited_once()

    async def test_inconsistent_semantic_graph_fails_before_explanation_without_repair(self):
        workspace, request, receipt, generator = self.fixture()
        calls = []
        async def observed(*args, **kwargs):
            calls.append(args)
            return await generator(*args, **kwargs)
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=observed, adapter_factory=FakeAdapter)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                patch('rea_job.contract_api.semantic_review_projection',
                      side_effect=ValueError('invalid_evidence'), create=True):
            with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                await job.run()
        self.assertEqual(len(calls), 1)
        self.assertEqual(job.model_call_count, 1)
        self.assertEqual(job.model_explanation_responses, {})
        self.assertIsNone(job.model_semantic_projection)
        self.assertIsNone(job.model_semantic_operations)
        self.assertEqual(len(job.private_raw_evidence), 3)
        FakeAdapter.last.close.assert_awaited_once()

    async def test_cleanup_failure_cannot_yield_export(self):
        workspace, request, receipt, generator = self.fixture()
        class BrokenClose(FakeAdapter):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.close = AsyncMock(side_effect=ValueError('cleanup_unconfirmed'))
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=generator, adapter_factory=BrokenClose)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            with self.assertRaisesRegex(ValueError, '^cleanup_unconfirmed$'):
                await job.run()
        self.assertFalse(job.cleanup_ok)

    async def test_cleanup_failure_preserves_initial_private_diagnostic(self):
        workspace, request, receipt, generator = self.fixture()
        class BrokenPrepare(FakeAdapter):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.close = AsyncMock(side_effect=ValueError('cleanup_unconfirmed'))

            async def prepare(self):
                error = ValueError('analysis_failed')
                error.detail = {'exit': 71, 'stderr': 'owned supervisor unavailable'}
                raise error

        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=generator, adapter_factory=BrokenPrepare)
        with self.assertRaisesRegex(ValueError, '^cleanup_unconfirmed$'):
            await job.run()
        self.assertEqual(job.history[-1], {'phase': 'failed', 'reason': 'analysis_failed',
            'detail': {'exit': 71, 'stderr': 'owned supervisor unavailable'}})

    async def test_rejected_ranges_preserve_complete_raw_cli_bytes_privately_before_cleanup(self):
        import developer_runtime as runtime
        workspace, request, receipt, _ = self.fixture()
        class ClearedAdapter(FakeAdapter):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.expected = {}
                async def clear():
                    self._records.clear()
                self.close = AsyncMock(side_effect=clear)
            def save_record(self, name, value):
                result = super().save_record(name, value)
                self.expected[name] = self.read_record(name)
                return result
        for invalid in ('range', 'type'):
            async def rejected(model, messages, schema, validator, timeout):
                if 'candidate_id' in schema['properties']:
                    return validator({'candidate_id': 's1', 'found': True}), {'unit_fixture': True}
                source = model_data(messages[-1]['content'])['evidence_view']['sources'][0]
                value = source_reviews(source['citation_id'], joined_source(source))[atomic_review_name(messages)]
                if invalid == 'range':
                    value['primary_source']['start_line'] = 0
                else:
                    value['claim']['type'] = 'unsupported-kind'
                return validator({atomic_review_name(messages): value}), {'unit_fixture': True}
            job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                         generator=rejected, adapter_factory=ClearedAdapter)
            turn = {'developer_contract': request, 'rea_import_receipt': receipt, 'chat_id': 'unit-chat',
                    'message_id': 'unit-message', 'auth': 'AUTH_MUST_NEVER_ENTER_EVIDENCE'}
            with tempfile.TemporaryDirectory(prefix='ear104-private-evidence-unit-') as directory:
                record_path = Path(directory) / 'request.json'
                with patch('rea_job.ReaJob', return_value=job), \
                     patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                     patch.object(runtime, 'terminal_message', new=AsyncMock()), \
                     patch.object(runtime, 'finish_lifecycle', new=AsyncMock()):
                    await run_owned(SimpleNamespace(CANCELLED='unit cancelled'), {'model': 'unit-model'},
                                    turn, workspace, record_path, {'model': 'unit-model'})
                failure = json.loads(record_path.read_bytes())
                evidence_path = record_path.with_name('request-evidence.json')
                private_raw = evidence_path.read_bytes()
                stored = json.loads(private_raw)
                with self.subTest(invalid=invalid):
                    self.assertEqual(failure['state'], 'failed')
                    self.assertEqual(failure['reason'], 'model_output_invalid')
                    self.assertEqual(stored['model_context_projection'], job.model_context_projection)
                    self.assertEqual(stored['model_semantic_projection'], job.model_semantic_projection)
                    self.assertEqual(stored['model_semantic_operations'], job.model_semantic_operations)
                    self.assertEqual(stored['model_context_projection']['omitted_fields'],
                                     ['entrypoint_roles', 'edges', 'edge_columns', 'application_overview',
                                      'view_coverage', 'trace.summary', 'trace.coverage', 'trace.limitations',
            'semantic_operations'])
                    self.assertNotIn('file', failure)
                    self.assertEqual(evidence_path.stat().st_mode & 0o777, 0o600)
                    self.assertNotIn(turn['auth'].encode(), private_raw)
                    self.assertEqual(stored['model']['digest'], 'a' * 64)
                    self.assertEqual(len(stored['raw_evidence']), 3)
                    self.assertEqual(ClearedAdapter.last._records, {})
                    for item in stored['raw_evidence']:
                        decoded = base64.b64decode(item['data'], validate=True)
                        name = item['file'].removesuffix('.json')
                        self.assertEqual(decoded, ClearedAdapter.last.expected[name])
                        self.assertEqual((len(decoded), hashlib.sha256(decoded).hexdigest()),
                                         (item['bytes'], item['sha256']))
                        self.assertEqual(json.loads(decoded)['evidence_id'], item['evidence_id'])
                        self.assertNotIn(item['data'], json.dumps(stored['history']))
                    self.assertTrue(job.cleanup_ok)

    async def test_failed_raw_membership_capture_never_masks_model_error_or_prevents_cleanup(self):
        workspace, request, receipt, _ = self.fixture()
        class MutatedBytes(FakeAdapter):
            corrupt = False
            def read_record(self, name):
                raw = super().read_record(name)
                return raw + b' ' if self.corrupt else raw
        async def rejected(model, messages, schema, validator, timeout):
            if 'candidate_id' in schema['properties']:
                return validator({'candidate_id': 's1', 'found': True}), {}
            MutatedBytes.last.corrupt = True
            raise ValueError('model_output_invalid')
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=rejected, adapter_factory=MutatedBytes)
        with patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}):
            with self.assertRaisesRegex(ValueError, '^model_output_invalid$'):
                await job.run()
        self.assertEqual(job.private_raw_evidence, [])
        self.assertEqual(job.history[-1]['phase'], 'private_evidence_capture_failed')
        self.assertTrue(job.cleanup_ok)
        MutatedBytes.last.close.assert_awaited_once()

    async def test_private_evidence_storage_failure_retains_original_error_and_finishes_cleanup(self):
        import developer_runtime as runtime
        workspace, request, receipt, _ = self.fixture()
        async def rejected(model, messages, schema, validator, timeout):
            if 'candidate_id' in schema['properties']:
                return validator({'candidate_id': 's1', 'found': True}), {}
            raise ValueError('model_output_invalid')
        job = ReaJob(workspace, request, 'unit-model', import_receipt=receipt,
                     generator=rejected, adapter_factory=FakeAdapter)
        turn = {'developer_contract': request, 'rea_import_receipt': receipt,
                'chat_id': 'unit-chat', 'message_id': 'unit-message', 'auth': 'unit-auth'}
        with tempfile.TemporaryDirectory(prefix='ear104-private-storage-unit-') as directory:
            with patch('rea_job.ReaJob', return_value=job), \
                 patch('rea_job.model_identity', return_value={'id': 'unit-model', 'digest': 'a' * 64}), \
                 patch.object(runtime, 'private_write', side_effect=OSError('unit disk full')), \
                 patch.object(runtime, 'terminal_message', new=AsyncMock()), \
                 patch.object(runtime, 'finish_lifecycle', new=AsyncMock()) as finish:
                await run_owned(SimpleNamespace(CANCELLED='unit cancelled'), {'model': 'unit-model'},
                                turn, workspace, Path(directory) / 'request.json', {'model': 'unit-model'})
                finish.assert_awaited_once()
        self.assertEqual(turn['developer_failure_reason'], 'model_output_invalid')
        self.assertTrue(turn['rea_private_evidence_unavailable'])
        self.assertTrue(job.cleanup_ok)
        self.assertEqual(len(job.private_raw_evidence), 3)


class StructuredTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_common_real_http_stream_uses_capability_schema_and_validator(self):
        requests = []
        app, trace, all_refs, sources = topology_fixture()
        selection = explanation_source_selection(trace, all_refs, app)
        citations = [ref for ref in all_refs if ref['citation_id'] in selection['citation_ids']]
        source = citations[0]['text']
        citation_id = citations[0]['citation_id']
        bindings, binding_note = explanation_review_sources(app, citations)
        data = {'evidence_view': explanation_context(trace, citations, app, selection=selection,
                                                    review_binding=binding_note)}
        schema = explanation_schema(citations, review_sources=bindings)
        response_value = {**source_reviews(citation_id, source), 'claims': [], 'limitations': []}
        async def respond(reader, writer):
            head = await reader.readuntil(b'\r\n\r\n')
            length = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                              if line.lower().startswith(b'content-length:')))
            requests.append(json.loads(await reader.readexactly(length)))
            response = json.dumps({'model': 'unit-model', 'done': True,
                'message': {'content': json.dumps(response_value)}}).encode() + b'\n'
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: ' + str(len(response)).encode() + b'\r\n\r\n' + response)
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(respond, '127.0.0.1', 0)
        async with server:
            value, metrics = await generate_structured('unit-model',
                [{'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}],
                schema, lambda value: validate_explanation(value, citations, review_sources=bindings),
                port=server.sockets[0].getsockname()[1])
        self.assertEqual(len(value['claims']), 8)
        self.assertTrue(all(claim['source_expressions'] == [{'citation_id': citation_id, 'expression': source}]
                            for claim in value['claims']))
        self.assertEqual(requests[0]['format'], schema)
        received = json.loads(requests[0]['messages'][0]['content'])
        self.assertEqual(received, data)
        self.assertTrue(all(set(row) == {'citation_id', 'path', 'lines'}
                            for row in received['evidence_view']['sources']))
        self.assertNotIn(sources['unrelated.js'], json.dumps(received, ensure_ascii=False))
        # json.dumps on the actual transport retains insertion order; canonical
        # metric hashes alone cannot prove what order reached Ollama's grammar.
        wire = requests[0]['format']['properties']
        self.assertEqual(list(wire), [*REVIEW_FIELDS, 'claims', 'limitations'])
        for name in ('claims', 'limitations'):
            self.assertEqual(wire[name]['maxItems'], 0)
        for name in REVIEW_FIELDS:
            self.assertEqual(list(wire[name]['properties']), ['claim', 'primary_source', 'supporting_sources'])
            self.assertEqual(wire[name]['properties']['primary_source']['properties']['citation_id']['enum'],
                             bindings.get(name, selection['citation_ids']))
            self.assertEqual(wire[name]['properties']['supporting_sources']['items']['properties']
                             ['citation_id']['enum'], selection['citation_ids'])
        self.assertEqual(requests[0]['options'], {'temperature': 0, 'num_ctx': 262144})
        self.assertFalse(requests[0]['think'])
        self.assertGreater(metrics['outputbytes'], 0)


class DiskSeedBindingTests(unittest.TestCase):
    """Source identity from selected-seed topology, never a no-write oracle."""
    def fixture(self, first='ui/entry.js', second='worker/other.js'):
        text = ('const caption = "sample";\r\n'
                'receiver(/* 🪐 */ (value) => {\r\n'
                '  return helper(value);\r\n'
                '});\r\n')
        lines = text.splitlines(keepends=True)
        begin = len(lines[1][:lines[1].index('(value)')].encode('utf-16-le')) // 2
        def nid(letter): return 'jag_node_' + letter * 64
        def evidence(path, start, end, state='observed'):
            return {'state': state, 'authority': 'ast-static-analysis' if state == 'observed'
                    else 'static-relationship-inference', 'confidence': 'exact',
                    'artifact': {'available': True, 'sha256': hashlib.sha256(text.encode()).hexdigest()},
                    'location': {'available': True, 'value': {'kind': 'source-range', 'source': path,
                        'start': {'line': start[0], 'column': start[1]},
                        'end': {'line': end[0], 'column': end[1]}}},
                    'limitations': [] if state == 'observed' else ['Static relation, not execution.']}
        nodes, edges = [], []
        for path, seed, handler, edge in ((first, 'a', 'b', 'c'), (second, 'd', 'e', 'f')):
            nodes.extend([{'node_id': nid(seed), 'kind': 'ipc-channel', 'observations': []},
                {'node_id': nid(handler), 'kind': 'ipc-handler', 'observations': [
                    {'label': 'same label', 'properties': {},
                     'evidence': evidence(path, (2, begin), (4, 1))}]}])
            edges.append({'edge_id': 'jag_edge_' + edge * 64, 'source_node_id': nid(handler),
                'target_node_id': nid(seed), 'relation': 'handles',
                'evidence': evidence(path, (2, 0), (4, 3), 'inferred')})
        graph = {'graph_id': 'jag_' + '1' * 64, 'nodes': nodes, 'edges': edges}
        app = record({'graph': graph})
        trace = record({'source_evidence_id': app['evidence_id'],
            'source_graph_id': graph['graph_id'],
            'seed_matches': [{'node_id': nid('a'), 'kind': 'ipc-channel'}]}, letter='b')
        refs = [{'citation_id': 'source:' + path, 'kind': 'source', 'path': path,
            'text': text, 'sha256': hashlib.sha256(text.encode()).hexdigest(),
            'start_line': 1, 'end_line': 4} for path in (first, second)]
        return app, trace, refs

    def bind(self, app, trace, refs):
        function = getattr(rea_job_api, 'explanation_disk_sources', None)
        self.assertTrue(callable(function), 'New seed-handler source binding API is required')
        return function(app, trace, refs)

    def test_selected_seed_ignores_same_named_unrelated_handler_and_preserves_authority(self):
        app, trace, refs = self.fixture()
        original = copy.deepcopy((app, trace, refs))
        bindings, descriptor = self.bind(app, trace, refs)
        self.assertEqual(bindings, {'disk_write_operations_review': [refs[0]['citation_id']]})
        self.assertEqual(descriptor['status'], 'bound_source_identity')
        self.assertEqual(len(descriptor['proofs']), 1)
        proof = descriptor['proofs'][0]
        self.assertEqual(proof['sha256'], refs[0]['sha256'])
        self.assertEqual(proof['handler_state'], 'observed')
        self.assertEqual(proof['relation_state'], 'inferred')
        self.assertEqual(proof['relation_limitations'], ['Static relation, not execution.'])
        self.assertIn('No complete callee closure', descriptor['scope'])
        self.assertEqual((app, trace, refs), original)
        proof['handler_location']['start']['line'] = 999
        self.assertEqual((app, trace, refs), original)  # No alias back into raw Evidence.

    def test_renames_and_multiple_actual_handlers_keep_every_verified_candidate(self):
        for paths in (('ui/entry.js', 'worker/other.js'), ('renamed/a.js', 'renamed/b.js')):
            app, trace, refs = self.fixture(*paths)
            app['normalized_result']['graph']['edges'][1]['target_node_id'] = trace['normalized_result']['seed_matches'][0]['node_id']
            bindings, descriptor = self.bind(app, trace, refs)
            self.assertEqual(bindings['disk_write_operations_review'], [r['citation_id'] for r in refs])
            self.assertEqual({p['path'] for p in descriptor['proofs']}, set(paths))
            self.assertEqual(len(descriptor['proofs']), 2)

    def test_truly_absent_seed_or_trace_bindings_are_unknown_not_positive_absence(self):
        variants = ('none', 'sparse', 'no_trace_ids', 'no_seed_field', 'empty_seed_list', 'no_handles', 'unknown_relation', 'unknown_handler', 'unavailable_location', 'unavailable_artifact')
        for variant in variants:
            app, trace, refs = self.fixture()
            graph, result = app['normalized_result']['graph'], trace['normalized_result']
            if variant == 'none': app, trace = None, None
            elif variant == 'sparse': app['normalized_result'], trace['normalized_result'] = {}, {}
            elif variant == 'no_trace_ids':
                result.pop('source_evidence_id'); result.pop('source_graph_id')
            elif variant == 'no_seed_field': result.pop('seed_matches')
            elif variant == 'empty_seed_list': result['seed_matches'] = []
            elif variant == 'no_handles': graph['edges'] = []
            elif variant == 'unknown_relation': graph['edges'][0]['evidence']['state'] = 'unknown'
            elif variant == 'unknown_handler': graph['nodes'][1]['observations'][0]['evidence']['state'] = 'unknown'
            elif variant == 'unavailable_location': graph['nodes'][1]['observations'][0]['evidence']['location'] = {'available': False, 'value': None}
            elif variant == 'unavailable_artifact': graph['nodes'][1]['observations'][0]['evidence']['artifact'] = {'available': False, 'sha256': None}
            with self.subTest(variant=variant):
                bindings, descriptor = self.bind(app, trace, refs)
                self.assertEqual(bindings, {})
                self.assertEqual(descriptor['status'], 'unknown_binding')
                self.assertTrue(descriptor['fallback'])
                self.assertIn('not absence', descriptor['scope'])

    def test_present_wrong_trace_seeds_or_bindings_fail_closed(self):
        variants = ('wrong_evidence', 'wrong_graph', 'partial_ids', 'seeds_null', 'seeds_mapping',
                    'seed_not_object', 'seed_id_null', 'unknown_seed', 'wrong_seed_kind', 'duplicate_seed', 'dangling_handler')
        for variant in variants:
            app, trace, refs = self.fixture(); result = trace['normalized_result']
            if variant == 'wrong_evidence': result['source_evidence_id'] = 'ev_' + 'f' * 64
            elif variant == 'wrong_graph': result['source_graph_id'] = 'jag_' + 'f' * 64
            elif variant == 'partial_ids': result.pop('source_graph_id')
            elif variant == 'seeds_null': result['seed_matches'] = None
            elif variant == 'seeds_mapping': result['seed_matches'] = {}
            elif variant == 'seed_not_object': result['seed_matches'] = [True]
            elif variant == 'seed_id_null': result['seed_matches'][0]['node_id'] = None
            elif variant == 'unknown_seed': result['seed_matches'][0]['node_id'] = 'jag_node_' + 'f' * 64
            elif variant == 'wrong_seed_kind': result['seed_matches'][0]['kind'] = 'ipc-handler'
            elif variant == 'duplicate_seed': result['seed_matches'] *= 2
            elif variant == 'dangling_handler': app['normalized_result']['graph']['edges'][0]['source_node_id'] = 'jag_node_' + 'f' * 64
            with self.subTest(variant=variant), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                self.bind(app, trace, refs)

    def test_duplicate_node_source_or_edge_identities_fail_before_binding(self):
        for variant in ('node_id', 'edge_id', 'source_id', 'source_path', 'source_hash'):
            app, trace, refs = self.fixture(); graph = app['normalized_result']['graph']
            if variant == 'node_id': graph['nodes'].append(copy.deepcopy(graph['nodes'][0]))
            elif variant == 'edge_id': graph['edges'].append(copy.deepcopy(graph['edges'][0]))
            elif variant == 'source_id': refs.append(copy.deepcopy(refs[0]))
            elif variant == 'source_path': refs.append({**refs[0], 'citation_id': 'source:different-id'})
            elif variant == 'source_hash': refs[0]['sha256'] = 'f' * 64
            with self.subTest(variant=variant), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                self.bind(app, trace, refs)

    def test_present_invalid_locations_hashes_and_availability_are_not_missing_metadata(self):
        variants = ('location_kind', 'available_int', 'available_string', 'true_without_value',
            'false_with_value', 'artifact_available_int', 'artifact_hash', 'foreign_source',
            'line_bool', 'column_bool', 'out_of_lines', 'out_of_columns', 'reversed', 'outside_edge')
        for variant in variants:
            app, trace, refs = self.fixture(); graph = app['normalized_result']['graph']
            evidence = graph['nodes'][1]['observations'][0]['evidence']; location = evidence['location']; value = location['value']
            if variant == 'location_kind': value['kind'] = 'artifact-path'
            elif variant == 'available_int': location['available'] = 1
            elif variant == 'available_string': location['available'] = 'true'
            elif variant == 'true_without_value': location['value'] = None
            elif variant == 'false_with_value': location['available'] = False
            elif variant == 'artifact_available_int': evidence['artifact']['available'] = 1
            elif variant == 'artifact_hash': evidence['artifact']['sha256'] = 'f' * 64
            elif variant == 'foreign_source': value['source'] = 'not-authorized.js'
            elif variant == 'line_bool': value['start']['line'] = True
            elif variant == 'column_bool': value['start']['column'] = False
            elif variant == 'out_of_lines': value['end']['line'] = 1000
            elif variant == 'out_of_columns': value['end']['column'] = 1000
            elif variant == 'reversed': value['start'], value['end'] = value['end'], value['start']
            elif variant == 'outside_edge': value['start'] = {'line': 1, 'column': 0}
            with self.subTest(variant=variant), self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
                self.bind(app, trace, refs)

    def test_verified_disk_scope_reaches_actual_post_and_rejects_foreign_primary_without_repair(self):
        async def exercise():
            app, trace, refs = self.fixture()
            bindings, descriptor = self.bind(app, trace, refs)
            name = 'disk_write_operations_review'
            schema = rea_job_api.contract_api.named_explanation_review_schema(name, refs, review_sources=bindings)
            bare = source_reviews(refs[0]['citation_id'], refs[0]['text'])[name]
            bare['claim']['text'] = '  Quoted "value" and 🪐 remain literal.  '
            responses = [{name: copy.deepcopy(bare)}, {name: copy.deepcopy(bare)}]
            responses[1][name]['primary_source']['citation_id'] = refs[1]['citation_id']
            sent = []
            async def respond(reader, writer):
                head = await reader.readuntil(b'\r\n\r\n')
                length = int(next(line.split(b':', 1)[1] for line in head.split(b'\r\n')
                                  if line.lower().startswith(b'content-length:')))
                sent.append(json.loads(await reader.readexactly(length)))
                response = json.dumps({'done': True, 'message': {'content': json.dumps(responses[len(sent)-1])}}).encode()+b'\n'
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: '+str(len(response)).encode()+b'\r\n\r\n'+response)
                await writer.drain(); writer.close(); await writer.wait_closed()
            server = await asyncio.start_server(respond, '127.0.0.1', 0)
            validator = lambda value: rea_job_api.contract_api.validate_named_explanation_review(name, value, refs, review_sources=bindings)
            async with server:
                port = server.sockets[0].getsockname()[1]
                value, _ = await generate_structured('unit-model', [{'role': 'user', 'content': 'Synthetic source-binding transport.'}], schema, validator, port=port)
                self.assertEqual(value, responses[0])
                with self.assertRaises(ValueError):
                    await generate_structured('unit-model', [{'role': 'user', 'content': 'Synthetic source-binding transport.'}], schema, validator, port=port)
            self.assertEqual(len(sent), 2)  # No retry, source substitution or content repair.
            for post in sent:
                fields = post['format']['properties'][name]['properties']
                self.assertEqual(fields['primary_source']['properties']['citation_id']['enum'], [refs[0]['citation_id']])
                self.assertEqual(fields['supporting_sources']['items']['properties']['citation_id']['enum'], [r['citation_id'] for r in refs])
                self.assertEqual(fields['supporting_sources']['maxItems'], 3)
                self.assertEqual(post['options'], {'temperature': 0, 'num_ctx': 262144})
                self.assertIs(post['think'], False)
            self.assertEqual(descriptor['status'], 'bound_source_identity')
        asyncio.run(exercise())

    def test_utf16_astral_boundaries_and_crlf_are_checked_without_normalizing_source(self):
        app, trace, refs = self.fixture(); graph = app['normalized_result']['graph']
        before = copy.deepcopy((app, trace, refs))
        bindings, descriptor = self.bind(app, trace, refs)
        self.assertEqual(bindings['disk_write_operations_review'], [refs[0]['citation_id']])
        self.assertEqual(descriptor['proofs'][0]['handler_location']['start']['line'], 2)
        self.assertEqual((app, trace, refs), before)
        line = refs[0]['text'].splitlines(keepends=True)[1]
        interior = len(line[:line.index('🪐')].encode('utf-16-le')) // 2 + 1
        graph['nodes'][1]['observations'][0]['evidence']['location']['value']['start']['column'] = interior
        with self.assertRaisesRegex(ValueError, '^invalid_evidence$'):
            self.bind(app, trace, refs)



if __name__ == '__main__':
    unittest.main()
