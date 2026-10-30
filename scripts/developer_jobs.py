"""Owned local developer jobs. Plans/prose never confer execution authority.

The authenticated task module creates a workspace; the selected existing local
model proposes source changes and receives actual compiler/test feedback. OS
confinement belongs to developer_workspace, not to the model's instructions.
"""
import asyncio
import copy
from contextvars import ContextVar
import hashlib
import json
import math
from pathlib import Path
import re
import time
import unicodedata
from developer_review import (build_review_messages, review_schema, validate_review,
                              with_reconsideration, RECONSIDERATION_BYTES)
from runtime_diagnostics import clean_job_progress
from developer_intent import DEVELOPER_LIMIT_S
from developer_data import DataError
from developer_context import (framed_context, decode_context, context_size,
                               CONTEXT_FRAME_INSTRUCTION)
from developer_python_diagnostics import python_traceback_summary

SOURCE_VERIFICATION_ACTION = ('Return files:[], edits:[]. Preserve every source byte. '
    'Run existing checks/SQL. Report failures or static disagreement; '
    'finish:true requests host verification.')

_STREAM_PROGRESS = ContextVar('developer_stream_progress', default=None)

MAX_ROUNDS = 12
GENERATION_LIMIT_S = 900
MAX_PLAN_BYTES = 1024 * 1024
# The prompt budget of a 262144-token context (256K for every service, 2026-10-29): the reply
# reserve and template room taken out, one byte per token. It was 27648 for the 32768 window.
CONTEXT_BYTES = 262144 - 4096 - 1024
MACOS_API_EXAMPLE_ID = 'earendel_macos.counter.v1'
MACOS_API_EXAMPLE = '''mod earendel_macos;
use earendel_macos::{Application, Canvas, Color, Key};
#[derive(Default)]
struct Counter { elapsed: f64, value: u64 }
impl Application for Counter {
    fn tick(&mut self, delta: f64) {
        self.elapsed += delta;
        while self.elapsed >= 0.5 {
            self.elapsed -= 0.5; self.value += 1;
        }
    }
    fn key(&mut self, key: Key) {
        if key == Key::Space { *self = Self::default(); }
    }
    fn render(&mut self, canvas: &Canvas) {
        canvas.clear(Color::rgb(0.1, 0.1, 0.1));
        canvas.text(12.0, 24.0, 16.0, &self.value.to_string(), Color::rgb(1.0, 1.0, 1.0));
    }
}
fn main() -> Result<(), String> {
    earendel_macos::run("Counter", 320.0, 180.0, Counter::default())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn callbacks_accumulate_small_deltas() {
        let mut state = Counter::default();
        for _ in 0..3 { state.tick(0.125); }
        assert_eq!(state.value, 0);
        state.tick(0.125); assert_eq!(state.value, 1);
        state.tick(0.125); state.key(Key::Space);
        assert_eq!((state.elapsed, state.value), (0.0, 0));
    }
}'''
PROFILES = {'rust_build', 'rust_test',
            'python_check', 'python_test', 'node_check', 'node_test', 'sqlite_migrate'}
PLAN_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['files', 'checks', 'finish', 'summary'],
    'properties': {
        'files': {'type': 'array', 'maxItems': 32, 'items': {
            'type': 'object', 'additionalProperties': False,
            'required': ['path', 'content'], 'properties': {
                'path': {'type': 'string'}, 'content': {'type': 'string'}}}},
        'edits': {'type': 'array', 'maxItems': 32, 'items': {
            'type': 'object', 'additionalProperties': False,
            'required': ['path', 'before_sha256', 'old', 'new'], 'properties': {
                'path': {'type': 'string', 'minLength': 1, 'maxLength': 240},
                'before_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                'old': {'type': 'string', 'minLength': 1, 'maxLength': 131072},
                'new': {'type': 'string', 'maxLength': 131072}}}},
        'checks': {'type': 'array', 'maxItems': 8, 'items': {
            'type': 'object', 'additionalProperties': False,
            'required': ['profile', 'path'], 'properties': {
                'profile': {'type': 'string', 'enum': sorted(PROFILES - {'sqlite_migrate'})},
                'path': {'type': 'string'}}}},
        'finish': {'type': 'boolean'}, 'summary': {'type': 'string'},
    },
}
INSTRUCTION = '''You implement the user's actual local project. Return only the
specified JSON plan, complete source files and checks; no Markdown fences.
Return one top-level object with required files, checks, finish and summary:
{"files":[],"checks":[],"finish":false,"summary":"..."}.
Each file entry is {path,content}; each check entry is {profile,path}.
Optional edits is a top-level array of edit objects, never a standalone edit.
Source paths are relative to the granted workspace. Never use external files,
network dependencies, installation, raw shell commands or cloud services.
Use the selected existing local runtime. You may repair files after actual
compiler/test feedback; finish is only a request to verify, not a success claim.
When existing application source has failed checks, submit nonempty files or
edits containing the actual repair. An empty plan cannot repair failed checks.
For small repairs prefer optional edits instead of repeating complete files:
{path,before_sha256,old,new}. Use the exact observed source_sha256 for that file;
old must be nonempty literal source occurring exactly once. No regex or shell.
Multiple edits to one file must use the same original source_sha256 and
non-overlapping old fragments, each occurring exactly once in that original.
All replacements apply simultaneously, never to an earlier replacement result.
If a whole block and an inner fragment overlap, combine all changes into one
edit of the original containing block, or supply the complete repaired file.
Never include an edited path in files too.
Edits only change existing application files, never the immutable host tool.
Rust: write main.rs with runnable code and real unit tests; stdlib only unless
the user project already has offline dependencies. For a new Rust project use
root main.rs, no Cargo.toml, external crates or build.rs. For a new graphical macOS
project, use the supplied earendel_macos module through its complete public API;
do not recreate Objective-C bindings or change the host support file.
host_support.path already exists and is read-only: MUST NOT include it in files
or edits. Including it rejects the whole batch before any application write.
Match the exact supplied callback signatures, including their return types.
Implement the actual application logic, rendering, keyboard controls and behavior tests.
Path-dependent behavior needs real ordered history, never reconstruction from position+count.
Derive Eq/Copy only if every field supports it: floats lack Eq; Vec lacks Copy.
Do not replace a graphical Rust application with HTML or a terminal program.
Canvas drawing/render requires the native GUI callback with an AppKit context.
Never invoke drawing or render from CLI unit tests. Test actual logic/tick/key
without drawing; native rendering and input observation are separate checks.
Test actual event ordering, including several inputs before one tick, and finite
boundary states/full capacity when relevant. Loops that search for available
capacity must handle exhaustion and terminate.
Python backend: stdlib HTTP server binding 127.0.0.1 and unittest tests. Node
frontend: complete HTML/CSS/JS, accessible controls and node:test tests; real
local API integration when requested, no invented successful responses.
Include actual tests for the requested behavior. The host runs mandatory build
and tests after every source change even when you omit checks. Use finish:true
when you have supplied the complete requested project; failed tests trigger
correction. Before changing application logic, compare expected/actual results
and the test fixture with the requested behavior. Repair incoherent fixtures or
assertions while preserving correct behavior and meaningful assertions. Never
delete or ignore tests, or claim PASS without actual verification.
Rust unit tests belong in main.rs under #[cfg(test)] mod tests { use super::*; ... };
Keep module declarations, API imports and application implementations available
in both normal builds and --test builds; do not gate shared APIs with #[cfg(not(test))].
Each behavior test must assert expected observable state or output. Callback
tests must verify effects on real application state, not merely invoke a method
or assert that unrelated state remains unchanged.
rust_test compiles the named file as a standalone test crate, it does not import
another main.rs or discover a tests directory. Use rust_build/rust_test with
path main.rs. Cargo profiles are unavailable; never request them.
Python/Node test path is an empty string
for the workspace default. Subsequent plans can read the full admitted
source snapshot and feedback, preserving existing unrelated files.
'''

# Keep the established Rust/compatibility prompt byte-identical. Other local
# runtimes need the same general contract, without instructions for Rust code
# layout, derives or the macOS drawing SDK. Exact blocks avoid broad sentence
# filtering that could accidentally remove behavior/testing constraints.
RUST_INSTRUCTION_BLOCKS = (
    '''Rust: write main.rs with runnable code and real unit tests; stdlib only unless
the user project already has offline dependencies. For a new Rust project use
root main.rs, no Cargo.toml, external crates or build.rs. For a new graphical macOS
project, use the supplied earendel_macos module through its complete public API;
do not recreate Objective-C bindings or change the host support file.
''',
    'Match the exact supplied callback signatures, including their return types.\n',
    '''Derive Eq/Copy only if every field supports it: floats lack Eq; Vec lacks Copy.
Do not replace a graphical Rust application with HTML or a terminal program.
Canvas drawing/render requires the native GUI callback with an AppKit context.
Never invoke drawing or render from CLI unit tests. Test actual logic/tick/key
without drawing; native rendering and input observation are separate checks.
''',
    '''Rust unit tests belong in main.rs under #[cfg(test)] mod tests { use super::*; ... };
Keep module declarations, API imports and application implementations available
in both normal builds and --test builds; do not gate shared APIs with #[cfg(not(test))].
''',
    '''rust_test compiles the named file as a standalone test crate, it does not import
another main.rs or discover a tests directory. Use rust_build/rust_test with
path main.rs. Cargo profiles are unavailable; never request them.
''',
)
NON_RUST_INSTRUCTION = INSTRUCTION
for _rust_block in RUST_INSTRUCTION_BLOCKS:
    if NON_RUST_INSTRUCTION.count(_rust_block) != 1:
        raise RuntimeError('actor_instruction_block_changed')
    NON_RUST_INSTRUCTION = NON_RUST_INSTRUCTION.replace(_rust_block, '', 1)


def actor_instruction(runtime):
    """Unsupported runtimes retain the established conservative instruction."""
    return NON_RUST_INSTRUCTION if runtime in ('node', 'python') else INSTRUCTION


def non_rust_context_prerequisites(prerequisites):
    """Model view for Node/Python only; exact host facts stay in provenance.

    Rust compilation/signing prerequisites cannot affect these plan profiles.
    Recognize only the existing production values, retaining unknown metadata.
    This projection never changes admission, tool selection or the workspace.
    """
    result = copy.deepcopy(prerequisites)
    for key, expected in (('app_signing_available', True),
                          ('compiler_children', 'trusted_rustc_clang_only')):
        if key in result and type(result[key]) is type(expected) and result[key] == expected:
            del result[key]
    if type(result.get('sdk_available')) is bool:
        del result['sdk_available']
    disabled = result.get('disabled_profiles')
    if disabled == {'cargo_build': 'untrusted_build_script_lifecycle',
                    'cargo_test': 'untrusted_build_script_lifecycle'}:
        del result['disabled_profiles']
    tools = result.get('tools_available')
    if isinstance(tools, dict):
        for name in ('cargo', 'clang', 'rustc'):
            if type(tools.get(name)) is bool:
                del tools[name]
    return result


# Used only after every established context representation overflows. The
# strict plan schema and host checks remain the execution authority. Keep Rust
# on its original instructions; its SDK and standalone build rules differ.
COMPACT_NON_RUST_INSTRUCTION = '''Implement full request+real tests; schema JSON only. finish requests verification,
never proves success. Selected runtime/host contracts; workspace-relative sources.
No external files/cloud/dependencies/install/shell/host_support writes.
Failed checks need nonempty source repairs. Preserve correct behavior/unrelated
files/meaningful tests; compare expected/actual/fixtures to request. No fake PASS.
Assert state/output, event order/conflicts/boundaries/capacity; retain real history,
not position/count reconstruction. Searches terminate. Implement requested logic,
rendering/keyboard/accessibility/real API; no fake responses or TODO/prose substitutes.
Edits: current hash, unique nonempty literal old, no regex. Same-file edits use
one original hash+nonoverlapping originals simultaneously; merge overlaps or
replace file. No path in files and edits. Node=node:test; Python=stdlib HTTP on
127.0.0.1+unittest. Empty test path=default; python_test=directory. Mandatory checks
after changes. Full behavior/tests before finish:true. Complete batches of one/two
paths; stored sources/feedback follow.
'''


NODE_PREVIEW_SPEC = '''Native Node preview serves index.html and its local HTML/CSS/JS assets. For a
local API, server.mjs exports function handleRequest(req,res), using standard
Node HTTP request/response objects. The host imports that handler and owns the
listener: do not call listen(), choose ports, or start another server process.
Frontend requests use same-origin /api/... paths. Existing backend files remain
unchanged unless the user explicitly asks to change them. Missing local modules
must be reported; do not install dependencies or invent placeholder responses.
For changes spanning several frontend files, use small complete plans, changing
one or two source paths per iteration. Return the current batch, not every file.
Keep finish:false while any requested behavior or meaningful tests are incomplete,
even when current checks pass. Subsequent iterations receive the actual source
snapshot and check feedback: preserve completed work, implement remaining parts
and repair observed failures. Use finish:true only after the full original
request is implemented. Do not narrow the request or substitute TODOs,
placeholder responses or prose for working code.
'''

SQLITE_MIGRATION_SPEC = '''The host granted a copied SQLite database for this current request.
Write migration.sql as complete SQL statements ending in semicolons. The host
opens the database, owns BEGIN/COMMIT/ROLLBACK, increments user_version once and
executes SQL on a physical staged copy. Never include transactions, savepoints,
PRAGMA, ATTACH/DETACH, extensions, triggers, virtual tables or temporary schemas.
Use the actual selected schema below; preserve existing rows and identifiers,
and implement requested backfill/constraints/version compatibility. No database
path, file access, Python connection code, shell command or installation is needed.
SQLite cannot add a NOT NULL column without a default to populated rows. When
the requested final schema forbids a DEFAULT, rebuild the table and copy/backfill
its rows under the host-owned transaction, preserving all required constraints.
SQLite error feedback gives a closed category and engine code/name; use it to
change the failing source before retrying, rather than repeating unchanged SQL.
sqlite_migrate path migration.sql is a mandatory host check, even if omitted.
Normal Python/Node/Rust tests cannot read copied database files or stages.
SQLite tests: Python sqlite3/unittest, synthetic DBs; python_test tests.
Passing this check does not promote the copy. Final static review and verified
source upload precede the host's one atomic promotion; any earlier failure/Stop
leaves the current copy unchanged. Previous immutable versions allow rollback.
Limits: 8 MiB database, 128 KiB SQL, 64 statements, total stage at most30 seconds.
'''

COMPACT_NODE_PREVIEW_SPEC = '''Host serves index.html/local assets and imports server.mjs handleRequest(req,res)
with standard Node HTTP objects. Host owns listener/port/process: no listen() or
other server. Use same-origin /api/...; preserve backend unless requested.
Node API and host-owned copied SQLite migration are separate workflows.
'''

COMPACT_SQLITE_MIGRATION_SPEC = '''Selected SQLite COPY/schema. migration.sql: complete SQL ending semicolons.
Host owns physical stage/BEGIN/COMMIT/ROLLBACK/one user_version increment.
Deny transactions/savepoints/PRAGMA/ATTACH/DETACH/extensions/triggers/virtual
or temp schemas. Migration SQL: no DB/file access/connections/shell/install. Keep
rows/IDs/requested backfill/constraints/version boundary. Populated NOT NULL
without DEFAULT: rebuild/copy/backfill preserving constraints. Fix engine errors;
never repeat failed SQL. Mandatory sqlite_migrate migration.sql stages only.
Normal tests cannot read DB/stages; synthetic sqlite3/unittest, python_test tests.
Only final static review+verified upload precede atomic host promotion; earlier
failure/Stop preserves current. Immutable previous versions allow rollback.
Limits8MiB DB/128KiB SQL/64statements/30s stage.
'''

def _path_key(path):
    return unicodedata.normalize('NFC', path).casefold()


def _invalid_plan(field, reason, **metadata):
    """Only validator-owned field names, reasons and constant bounds are exposed."""
    error = ValueError('invalid_plan')
    error.plan_error = {'field': field, 'reason': reason, **metadata}
    return error


def _literal_edit_error(reason, index, path, occurrences):
    """After hash/path admission, report only bounded literal-match diagnostics."""
    error = ValueError(reason)
    error.plan_error = {'field': f'edits[{index}].old', 'reason': reason,
        'path': path, 'edit_index': index, 'literal_occurrences': occurrences,
        'count_capped_at': 2, 'source_version_matches': True}
    return error


def _plan_bytes(text, field):
    try:
        return len(text.encode())
    except UnicodeError:
        raise _invalid_plan(field, 'invalid_utf8') from None


def validate_plan(value, *, migration_allowed=False):
    required = ('files', 'checks', 'finish', 'summary')
    if not isinstance(value, dict):
        raise _invalid_plan('$', 'type_mismatch', allowed=['object'])
    for field in required:
        if field not in value:
            raise _invalid_plan(field, 'missing_field')
    if not set(value) <= set(required) | {'edits'}:
        raise _invalid_plan('$', 'unexpected_fields', allowed=list(required) + ['edits'])
    if type(value['finish']) is not bool:
        raise _invalid_plan('finish', 'type_mismatch', allowed=['boolean'])
    if not isinstance(value['summary'], str):
        raise _invalid_plan('summary', 'type_mismatch', allowed=['string'])
    if len(value['summary']) > 2000:
        raise _invalid_plan('summary', 'limit_exceeded', limits={'max_chars': 2000})
    files, checks = value['files'], value['checks']
    for field, maximum in (('files', 32), ('checks', 8)):
        if not isinstance(value[field], list):
            raise _invalid_plan(field, 'type_mismatch', allowed=['array'])
        if len(value[field]) > maximum:
            raise _invalid_plan(field, 'limit_exceeded', limits={'max_items': maximum})
    seen = set()
    for index, item in enumerate(files):
        field = f'files[{index}]'
        if not isinstance(item, dict):
            raise _invalid_plan(field, 'type_mismatch', allowed=['object'])
        if set(item) != {'path', 'content'}:
            raise _invalid_plan(field, 'fields_mismatch', allowed=['path', 'content'])
        for key in ('path', 'content'):
            if not isinstance(item[key], str):
                raise _invalid_plan(field + '.' + key, 'type_mismatch', allowed=['string'])
        if _path_key(item['path']) in seen:
            raise _invalid_plan(field + '.path', 'duplicate_path')
        if _plan_bytes(item['content'], field + '.content') > 128 * 1024:
            raise _invalid_plan(field + '.content', 'limit_exceeded', limits={'max_bytes': 128 * 1024})
        seen.add(_path_key(item['path']))
    edits = value.get('edits', [])
    if not isinstance(edits, list):
        raise _invalid_plan('edits', 'type_mismatch', allowed=['array'])
    if len(edits) > 32:
        raise _invalid_plan('edits', 'limit_exceeded', limits={'max_items': 32})
    edit_paths = {}
    for index, item in enumerate(edits):
        field = f'edits[{index}]'
        if not isinstance(item, dict):
            raise _invalid_plan(field, 'type_mismatch', allowed=['object'])
        if set(item) != {'path', 'before_sha256', 'old', 'new'}:
            raise _invalid_plan(field, 'fields_mismatch', allowed=['path', 'before_sha256', 'old', 'new'])
        if not isinstance(item['path'], str):
            raise _invalid_plan(field + '.path', 'type_mismatch', allowed=['string'])
        if not item['path'] or len(item['path']) > 240:
            raise _invalid_plan(field + '.path', 'limit_exceeded', limits={'min_chars': 1, 'max_chars': 240})
        if _path_key(item['path']) in seen:
            raise _invalid_plan(field + '.path', 'duplicate_path')
        if not isinstance(item['before_sha256'], str):
            raise _invalid_plan(field + '.before_sha256', 'type_mismatch', allowed=['string'])
        if not re.fullmatch(r'[0-9a-f]{64}', item['before_sha256']):
            raise _invalid_plan(field + '.before_sha256', 'invalid_sha256', allowed=['^[0-9a-f]{64}$'])
        path_key = _path_key(item['path'])
        if path_key in edit_paths:
            previous_path, previous_sha = edit_paths[path_key]
            if previous_path != item['path']:
                raise _invalid_plan(field + '.path', 'duplicate_path')
            if previous_sha != item['before_sha256']:
                raise _invalid_plan(field + '.before_sha256', 'conflicting_source_sha256')
        if not isinstance(item['old'], str):
            raise _invalid_plan(field + '.old', 'type_mismatch', allowed=['string'])
        if not item['old']:
            raise _invalid_plan(field + '.old', 'limit_exceeded', limits={'min_chars': 1})
        if not isinstance(item['new'], str):
            raise _invalid_plan(field + '.new', 'type_mismatch', allowed=['string'])
        for key in ('old', 'new'):
            if _plan_bytes(item[key], field + '.' + key) > 128 * 1024:
                raise _invalid_plan(field + '.' + key, 'limit_exceeded', limits={'max_bytes': 128 * 1024})
        edit_paths[path_key] = (item['path'], item['before_sha256'])
    for index, item in enumerate(checks):
        field = f'checks[{index}]'
        if not isinstance(item, dict):
            raise _invalid_plan(field, 'type_mismatch', allowed=['object'])
        if set(item) != {'profile', 'path'}:
            raise _invalid_plan(field, 'fields_mismatch', allowed=['profile', 'path'])
        if not isinstance(item['profile'], str):
            raise _invalid_plan(field + '.profile', 'type_mismatch', allowed=['string'])
        profiles = PROFILES if migration_allowed is True else PROFILES - {'sqlite_migrate'}
        if item['profile'] not in profiles:
            raise _invalid_plan(field + '.profile', 'unsupported_value', allowed=sorted(profiles))
        if not isinstance(item['path'], str):
            raise _invalid_plan(field + '.path', 'type_mismatch', allowed=['string'])
        if item['profile'] == 'sqlite_migrate' and item['path'] not in ('', 'migration.sql'):
            raise _invalid_plan(field + '.path', 'unsupported_value', allowed=['', 'migration.sql'])
    if _plan_bytes(json.dumps(value, ensure_ascii=False), '$') > MAX_PLAN_BYTES:
        raise _invalid_plan('$', 'limit_exceeded', limits={'max_bytes': MAX_PLAN_BYTES})
    return value


def apply_plan_changes(workspace, plan, support=None, require_source_change=False, *, migration_allowed=False,
                       source_readonly=False):
    """Preflight exact replacements, then commit using the existing guarded writer."""
    from developer_workspace import MAX_FILE_BYTES, MAX_FILES, MAX_SOURCE_BYTES
    validate_plan(plan, migration_allowed=migration_allowed)
    if source_readonly and (plan['files'] or plan.get('edits')):
        # Sampling is advisory. Reject the whole batch, even identical copies,
        # before workspace reads/writes or edit preflight can publish anything.
        raise ValueError('source_preservation_required')
    # The workspace's reentrant lock prevents another operation on this owner
    # between hash validation and publication. No await occurs in this batch.
    with workspace._lock:
        if workspace._running:
            raise ValueError('workspace_busy')
        rows = workspace.list_files()
        sizes = {row['path']: row['bytes'] for row in rows}
        existing_case = {_path_key(path): path for path in sizes}
        changes = [(item['path'], item['content']) for item in plan['files']]
        for item in plan['files'] + plan.get('edits', []):
            path = item['path']
            workspace._parts(path)
            if support and _path_key(path) == _path_key(support['path']):
                raise ValueError('host_support_immutable')
            if _path_key(path) in existing_case and existing_case[_path_key(path)] != path:
                raise ValueError('project_path_alias')
        # Reject file/directory collisions and macOS equivalent parent names
        # before the first write, including collisions between planned files.
        paths = list(sizes) + [item['path'] for item in plan['files']] + [item['path'] for item in plan.get('edits', [])]
        file_keys = {_path_key(path) for path in paths}
        directories = {}
        for path in paths:
            parts = path.split('/')
            for count in range(1, len(parts)):
                parent = '/'.join(parts[:count])
                key = _path_key(parent)
                if key in file_keys:
                    raise ValueError('project_path_conflict')
                if key in directories and directories[key] != parent:
                    raise ValueError('project_path_alias')
                directories[key] = parent
        grouped_edits = {}
        for index, item in enumerate(plan.get('edits', [])):
            grouped_edits.setdefault(item['path'], []).append((index, item))
        for path, edits in grouped_edits.items():
            if path not in sizes:
                raise ValueError('edit_file_missing')
            source = workspace.read_file(path)
            if hashlib.sha256(source.encode()).hexdigest() != edits[0][1]['before_sha256']:
                raise ValueError('edit_version_mismatch')
            intervals = []
            for index, item in edits:
                offset = source.find(item['old'])
                if offset < 0:
                    raise _literal_edit_error('edit_source_missing', index, path, 0)
                if source.find(item['old'], offset + 1) >= 0:
                    raise _literal_edit_error('edit_source_ambiguous', index, path, 2)
                intervals.append((offset, offset + len(item['old']), item['new'], index))
            intervals.sort(key=lambda interval: interval[0])
            for left, right in zip(intervals, intervals[1:]):
                if right[0] < left[1]:
                    error = ValueError('edit_source_overlap')
                    # Report only the first conflict, original plan indices and
                    # half-open UTF-8 byte spans. Never expose source/replacements.
                    error.plan_error = {'field': 'edits', 'reason': 'edit_source_overlap',
                        'path': path, 'edit_indices': [left[3], right[3]],
                        'original_spans': [{'start_byte': len(source[:start].encode()),
                                            'end_byte': len(source[:end].encode())}
                                           for start, end, _, _ in (left, right)]}
                    raise error
            updated = source
            for start, end, replacement, _ in reversed(intervals):
                updated = updated[:start] + replacement + updated[end:]
            changes.append((path, updated))
        for path, content in changes:
            size = len(content.encode())
            if size > MAX_FILE_BYTES:
                raise ValueError('file_too_large')
            sizes[path] = size
        if len(sizes) > MAX_FILES or sum(sizes.values()) > MAX_SOURCE_BYTES:
            raise ValueError('source_limit')
        # Validate the entire batch first, including hashes and immutable paths.
        # Identical writes are not repairs and must not invalidate artifacts or
        # create rollback versions merely by repeating the existing source.
        changes = [(path, content) for path, content in changes
                   if path not in existing_case.values() or workspace.read_file(path) != content]
        if require_source_change and not changes:
            raise ValueError('source_change_required')
        written = []
        try:
            for path, content in changes:
                workspace.write_file(path, content)
                written.append(path)
        except (OSError, ValueError):
            failed = False
            for path in reversed(written):
                try:
                    workspace.rollback_file(path)
                except (OSError, ValueError):
                    failed = True
            if failed:
                raise ValueError('project_update_rollback_failed') from None
            raise


RUST_ERROR_SUMMARY_BYTES = 8192
_RUST_ERROR = re.compile(r'^error(?:\[(E\d{4})\])?:\s*(.*)$')
_RUST_SPAN = re.compile(r'^\s*(?:-->|:::)\s+(.+):(\d+):(\d+)\s*$')
_ANSI_ESCAPE = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')


def _rust_error_blocks(stderr, workspace_root=None):
    """Read compiler headers/spans/notes; source excerpts and warnings are noise."""
    current = None
    root = str(workspace_root).rstrip('/') + '/' if workspace_root is not None else None
    for line in _ANSI_ESCAPE.sub('', stderr).splitlines():
        header = _RUST_ERROR.match(line)
        if header:
            if current is not None:
                yield current
            message = header.group(2)
            # rustc's final error count is a footer, not another repair cause.
            current = None if message.startswith('aborting due to ') else {
                'code': header.group(1), 'message': message, 'locations': [], 'details': []}
            continue
        if re.match(r'^warning(?:\[[^]]+\])?:', line):
            if current is not None:
                yield current
            current = None
        if current is None:
            continue
        span = _RUST_SPAN.match(line)
        if span:
            path = span.group(1)
            if root and path.startswith(root):
                path = path[len(root):]
            value = path + ':' + span.group(2) + ':' + span.group(3)
            if value not in current['locations']:
                current['locations'].append(value)
            continue
        detail = re.match(r'^\s*(?:=\s*)?(?:help|note):\s*(.+)$', line)
        label = re.match(r'^\s*\|\s*[\^~\-]+\s+(.+)$', line)
        continuation = re.match(r'^\s+((?:expected|found)\s+.+)$', line)
        value = (detail.group(0).strip().lstrip('= ').strip() if detail else
                 label.group(1) if label else continuation.group(1) if continuation else None)
        if value:
            value = ' '.join(value.split())
            if value not in current['details']:
                current['details'].append(value)
    if current is not None:
        yield current


def rust_error_summary(feedback, workspace_root=None, max_bytes=RUST_ERROR_SUMMARY_BYTES):
    """Bound actual unique Rust causes without changing the retained raw results."""
    if type(max_bytes) is not int or max_bytes < 256:
        raise ValueError('invalid_diagnostic_limit')
    unique, parsed = {}, 0
    for item in feedback:
        profile = item.get('profile')
        if profile not in ('rust_build', 'rust_test', 'cargo_build', 'cargo_test'):
            continue
        for error in _rust_error_blocks(str(item.get('stderr', '')), workspace_root):
            parsed += 1
            # Compiler source lines and warning differences do not affect the
            # identity; distinct type/borrow details and locations still do.
            key = json.dumps(error, ensure_ascii=False, sort_keys=True)
            if key in unique:
                if profile not in unique[key]['profiles']:
                    unique[key]['profiles'].append(profile)
            else:
                unique[key] = {**error, 'profiles': [profile]}
    summary = {'errors': [], 'parsed_error_count': parsed, 'unique_error_count': len(unique),
               'deduplicated_error_count': parsed - len(unique), 'omitted_error_count': len(unique),
               'max_bytes': max_bytes}
    for error in unique.values():
        summary['errors'].append(error)
        summary['omitted_error_count'] -= 1
        if len(json.dumps(summary, ensure_ascii=False).encode()) > max_bytes:
            summary['errors'].pop()
            summary['omitted_error_count'] += 1
            # Keep compiler order: later, smaller records must not displace the
            # first observed cause. All excluded causes remain counted above.
            break
    return summary


async def _read_http_body(reader, headers, limit=2 * MAX_PLAN_BYTES):
    """Yield bounded decoded HTTP body fragments, without buffering a full response."""
    total = 0
    transfer = headers.get('transfer-encoding', '').lower()
    if transfer and transfer != 'chunked':
        raise ValueError('invalid_upstream_response')
    if transfer and 'content-length' in headers:
        raise ValueError('invalid_upstream_response')
    if transfer:
        while True:
            line = await reader.readline()
            if not line:
                raise ValueError('local_model_truncated')
            try:
                raw_size = line.split(b';', 1)[0].strip()
                if not re.fullmatch(b'[0-9a-fA-F]+', raw_size):
                    raise ValueError()
                size = int(raw_size, 16)
            except ValueError:
                raise ValueError('invalid_upstream_response') from None
            if not line.endswith(b'\r\n'):
                raise ValueError('invalid_upstream_response')
            if total + size > limit:
                raise ValueError('model_output_too_large')
            if size == 0:
                trailer_bytes = 0
                while True:
                    trailer = await reader.readline()
                    if not trailer:
                        raise ValueError('local_model_truncated')
                    trailer_bytes += len(trailer)
                    if trailer_bytes > 65536:
                        raise ValueError('invalid_upstream_response')
                    if trailer == b'\r\n':
                        return
                    if not trailer.endswith(b'\r\n') or b':' not in trailer:
                        raise ValueError('invalid_upstream_response')
            total += size
            while size:
                chunk = await reader.read(min(size, 65536))
                if not chunk:
                    raise ValueError('local_model_truncated')
                size -= len(chunk)
                yield chunk
            if await reader.readexactly(2) != b'\r\n':
                raise ValueError('invalid_upstream_response')
    elif 'content-length' in headers:
        raw_size = headers['content-length']
        if not re.fullmatch(r'[0-9]+', raw_size):
            raise ValueError('invalid_upstream_response')
        size = int(raw_size)
        if size > limit:
            raise ValueError('model_output_too_large')
        while size:
            chunk = await reader.read(min(size, 65536))
            if not chunk:
                raise ValueError('local_model_truncated')
            size -= len(chunk)
            yield chunk
    else:
        while chunk := await reader.read(65536):
            total += len(chunk)
            if total > limit:
                raise ValueError('model_output_too_large')
            yield chunk


def plan_schema_for_messages(messages):
    """Narrow known actor sampling; never grant workspace authority."""
    if (not isinstance(messages, list) or len(messages) != 2
            or not all(isinstance(message, dict) for message in messages)
            or messages[0].get('role') != 'system'
            or messages[0].get('content') not in (INSTRUCTION, NON_RUST_INSTRUCTION,
                COMPACT_NON_RUST_INSTRUCTION + CONTEXT_FRAME_INSTRUCTION)
            or messages[1].get('role') != 'user'):
        return PLAN_SCHEMA
    content = messages[1].get('content')
    if not isinstance(content, str) or len(content) > CONTEXT_BYTES:
        return PLAN_SCHEMA
    try:
        context = decode_context(content)
    except (ValueError, RecursionError):
        return PLAN_SCHEMA
    if not isinstance(context, dict) or context.get('task_phase') not in ('implement', 'repair', 'verify'):
        return PLAN_SCHEMA
    if (messages[0]['content'] in (NON_RUST_INSTRUCTION,
            COMPACT_NON_RUST_INSTRUCTION + CONTEXT_FRAME_INSTRUCTION)
            and context.get('runtime') not in ('node', 'python')):
        return PLAN_SCHEMA
    schema = PLAN_SCHEMA
    if isinstance(context.get('sqlite_migration'), dict):
        schema = copy.deepcopy(PLAN_SCHEMA)
        schema['properties']['checks']['items']['properties']['profile']['enum'].append('sqlite_migrate')
    source, feedback = context.get('source'), context.get('last_feedback')
    if (not isinstance(source, dict)
            or not all(isinstance(path, str) and isinstance(text, str) for path, text in source.items())):
        return PLAN_SCHEMA
    if (context.get('source_readonly') is True and source
            and context.get('runtime') in ('node', 'python')):
        verification = copy.deepcopy(schema)
        verification['properties']['files']['maxItems'] = 0
        verification['properties']['edits']['maxItems'] = 0
        return verification
    if context.get('task_phase') == 'verify':
        return schema
    if not source:
        creation = copy.deepcopy(schema)
        creation['properties']['files']['minItems'] = 1
        creation['properties']['files']['items']['properties']['path']['minLength'] = 1
        creation['properties']['files']['items']['properties']['content']['minLength'] = 1
        creation['properties']['edits']['maxItems'] = 0
        return creation
    current_duplicate_representation = (isinstance(feedback, list) and any(
        isinstance(row, dict) and row.get('reason') == 'invalid_plan'
        and isinstance(row.get('plan_error'), dict)
        and row['plan_error'].get('reason') == 'duplicate_path' for row in feedback))
    failed_checks = isinstance(feedback, list) and any(
        isinstance(row, dict) and isinstance(row.get('profile'), str)
        and row['profile'] in PROFILES and row.get('ok') is False for row in feedback)
    report = context.get('model_review')
    if (context.get('task_phase') == 'repair' and source
            and context.get('source_readonly') is not True
            and isinstance(report, dict) and report.get('finish') is False
            and not failed_checks and not current_duplicate_representation):
        # A static concern is not a failed executed check. Unfinished repair
        # needs source, while finish:true retains bounded critic disagreement.
        complete, full_files, edits = (copy.deepcopy(schema) for _ in range(3))
        complete['properties']['finish']['enum'] = [True]
        for repair in (full_files, edits):
            repair['properties']['finish']['enum'] = [False]
        full_files['properties']['files']['minItems'] = 1
        edits['required'].append('edits')
        edits['properties']['edits']['minItems'] = 1
        if context.get('repair_representation_xor') is True:
            full_files['properties']['edits']['maxItems'] = 0
            edits['properties']['files']['maxItems'] = 0
        completion = [] if context.get('review_repair_required') is True else [complete]
        if context.get('repair_strategy') == 'complete_files_after_repeated_unchanged_source':
            full_files['properties']['edits']['maxItems'] = 0
            return {'anyOf': [full_files, *completion]}
        return {'anyOf': [full_files, edits, *completion]}
    if (context.get('task_phase') != 'repair' or not isinstance(feedback, list)
            or not (current_duplicate_representation or failed_checks)):
        return schema
    duplicate_representation = (current_duplicate_representation
        or context.get('repair_representation_xor') is True)
    full_files, edits = copy.deepcopy(schema), copy.deepcopy(schema)
    full_files['properties']['files']['minItems'] = 1
    edits['required'].append('edits')
    edits['properties']['edits']['minItems'] = 1
    if duplicate_representation:
        # Remember this job's collision through subsequent failed checks.
        # Ordinary jobs retain their established valid mixed-batch schema.
        full_files['properties']['edits']['maxItems'] = 0
        edits['properties']['files']['maxItems'] = 0
    if context.get('repair_strategy') == 'complete_files_after_repeated_missing_edit':
        return full_files
    if context.get('repair_strategy') == 'complete_files_after_repeated_unchanged_source':
        full_files['properties']['edits']['maxItems'] = 0
        return full_files
    # The grammar converter cannot combine properties and anyOf in one node.
    # Complete object branches keep every original bound and required field.
    return {'anyOf': [full_files, edits]}


async def generate_plan(model, messages, timeout=GENERATION_LIMIT_S, port=11434,
                        model_default_thinking=False, response_profile='implement', *,
                        response_schema=None, response_validator=None, structured_presence_penalty=None,
                        structured_thinking=None):
    """Selected local model; only a complete done:true stream can yield a plan."""
    if type(model_default_thinking) is not bool:
        raise ValueError('invalid_generation_settings')
    if response_profile not in ('implement', 'review', 'structured'):
        raise ValueError('invalid_response_profile')
    if structured_presence_penalty is not None and (response_profile != 'structured'
            or type(structured_presence_penalty) not in (int, float)
            or structured_presence_penalty != 0):
        raise ValueError('invalid_generation_settings')
    if structured_thinking is not None and (response_profile != 'structured'
            or type(structured_thinking) is not bool or structured_thinking is not True):
        raise ValueError('invalid_generation_settings')
    if response_profile == 'structured':
        if not isinstance(response_schema, dict) or not callable(response_validator):
            raise ValueError('invalid_response_profile')
        schema = response_schema
    else:
        if response_schema is not None or response_validator is not None:
            raise ValueError('invalid_response_profile')
        schema = review_schema(PLAN_SCHEMA) if response_profile == 'review' else plan_schema_for_messages(messages)
    options = {'temperature': 0, 'num_ctx': 262144}
    if structured_presence_penalty is not None:
        options['presence_penalty'] = 0
    request = json.dumps({'model': model, 'messages': messages, 'format': schema,
        'stream': True, 'think': (structured_thinking if structured_thinking is not None
                                else None if model_default_thinking else False),
        'options': options}, ensure_ascii=False).encode()
    writer = None
    started = time.monotonic()
    metrics = {'firstcontent_ms': None, 'lastcontent_ms': None,
               'outputbytes': 0, 'thinkingbytes': 0}
    thought_hash = hashlib.sha256()
    content, pending, final = [], bytearray(), None

    def snapshot():
        return {**metrics, 'thinking_sha256': thought_hash.hexdigest(),
                'elapsed_ms': (time.monotonic() - started) * 1000}

    def decode_line(raw):
        nonlocal final
        if not raw.strip():
            return
        if final is not None:
            raise ValueError('local_model_invalid')
        try:
            response = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            raise ValueError('local_model_invalid') from None
        if not isinstance(response, dict):
            raise ValueError('local_model_invalid')
        if 'error' in response:
            metrics['upstream_error'] = str(response['error'])[:300]
            raise ValueError('local_model_failed')
        if response.get('model', model) != model or type(response.get('done')) is not bool:
            raise ValueError('local_model_invalid')
        message = response.get('message')
        if not isinstance(message, dict) or message.get('tool_calls'):
            raise ValueError('local_model_invalid')
        fragment, thinking = message.get('content', ''), message.get('thinking', '')
        if not isinstance(fragment, str) or not isinstance(thinking, str):
            raise ValueError('local_model_invalid')
        try:
            fragment_bytes, thinking_bytes = fragment.encode(), thinking.encode()
        except UnicodeError:
            raise ValueError('local_model_invalid') from None
        if (metrics['outputbytes'] + len(fragment_bytes) > MAX_PLAN_BYTES
                or metrics['thinkingbytes'] + len(thinking_bytes) > MAX_PLAN_BYTES):
            raise ValueError('model_output_too_large')
        if fragment:
            elapsed = (time.monotonic() - started) * 1000
            if metrics['firstcontent_ms'] is None:
                metrics['firstcontent_ms'] = elapsed
            metrics['lastcontent_ms'] = elapsed
            metrics['outputbytes'] += len(fragment_bytes)
            content.append(fragment)
        metrics['thinkingbytes'] += len(thinking_bytes)
        thought_hash.update(thinking_bytes)
        observer = _STREAM_PROGRESS.get()
        if observer and (fragment_bytes or thinking_bytes):
            observer({'outputbytes': metrics['outputbytes'], 'thinkingbytes': metrics['thinkingbytes']})
        if response['done']:
            final = response

    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection('127.0.0.1', port,
                                                           limit=2 * MAX_PLAN_BYTES)
            writer.write((f'POST /api/chat HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
                f'Content-Type: application/json\r\nContent-Length: {len(request)}\r\n'
                'Connection: close\r\n\r\n').encode() + request)
            await writer.drain()
            head = await reader.readuntil(b'\r\n\r\n')
            if len(head) > 65536:
                raise ValueError('invalid_upstream_response')
            lines = head.decode('iso-8859-1').split('\r\n')
            status = lines[0].split()
            if len(status) < 2 or status[0] not in ('HTTP/1.0', 'HTTP/1.1') or not status[1].isdigit():
                raise ValueError('invalid_upstream_response')
            if int(status[1]) != 200:
                raise ValueError('local_model_failed')
            headers = {}
            for line in lines[1:-2]:
                if ':' not in line:
                    raise ValueError('invalid_upstream_response')
                key, value = line.split(':', 1)
                key = key.lower().strip()
                if key in headers:
                    raise ValueError('invalid_upstream_response')
                headers[key] = value.strip()
            async for chunk in _read_http_body(reader, headers):
                pending.extend(chunk)
                while (newline := pending.find(b'\n')) >= 0:
                    raw = bytes(pending[:newline])
                    del pending[:newline + 1]
                    decode_line(raw)
                if len(pending) > 2 * MAX_PLAN_BYTES:
                    raise ValueError('model_output_too_large')
            if pending:
                decode_line(bytes(pending))
            if final is None:
                raise ValueError('local_model_incomplete')
            for key in ('load_duration', 'prompt_eval_duration', 'eval_duration',
                        'prompt_eval_count', 'eval_count', 'total_duration'):
                value = final.get(key)
                metrics[key] = value if type(value) in (int, float) and 0 <= value < float('inf') else None
            try:
                value = json.loads(''.join(content))
            except (ValueError, UnicodeError, RecursionError):
                raise _invalid_plan('$', 'invalid_json') from None
            if response_profile == 'structured':
                try:
                    validated = response_validator(value)
                except ValueError as error:
                    error.response_value = value
                    raise
                return validated, snapshot()
            branches = schema.get('anyOf', [schema])
            migration_allowed = any('sqlite_migrate' in branch['properties']['checks']['items']['properties']['profile']['enum']
                                    for branch in branches)
            plan = validate_plan(value, migration_allowed=migration_allowed)
            if response_profile == 'review':
                validate_review(plan, validator=validate_plan)
            return plan, snapshot()
    except TimeoutError:
        error = TimeoutError('local_model_timeout')
        error.metrics = snapshot()
        raise error from None
    except asyncio.CancelledError as error:
        error.metrics = snapshot()
        raise
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as original:
        error = ValueError('local_model_truncated')
        error.metrics = snapshot()
        raise error from original
    except ValueError as error:
        error.metrics = snapshot()
        raise
    finally:
        if writer:
            writer.close()
            try:
                async with asyncio.timeout(1):
                    await writer.wait_closed()
            except (OSError, TimeoutError):
                pass


async def generate_structured(model, messages, schema, validator, timeout=GENERATION_LIMIT_S, port=11434, *,
                              presence_penalty=None, thinking=None):
    """Shared local stream/limits; capability schema confers no developer actions."""
    return await generate_plan(model, messages, timeout=timeout, port=port,
                               response_profile='structured', response_schema=schema,
                               response_validator=validator, structured_presence_penalty=presence_penalty,
                               structured_thinking=thinking)


async def generate_review(model, messages, timeout=GENERATION_LIMIT_S, port=11434):
    """Independent no-action static reviewer, using the same owned transport."""
    return await generate_plan(model, messages, timeout=timeout, port=port,
                               model_default_thinking=False, response_profile='review')


SUCCESS_FEEDBACK_DEFAULTS = {'ok': True, 'exit_code': 0, 'timed_out': False,
                             'cancelled': False, 'stdout': '', 'stderr': ''}


def compact_actor_prerequisites(prerequisites):
    """Project host-selected tool paths to availability, without granting tools.

    Only the final actor fallback uses this view. Actual executable selection
    stays with the host; its complete snapshot is retained with generation.
    Unknown metadata shapes remain unchanged rather than inventing availability.
    """
    result = copy.deepcopy(prerequisites)
    tools = result.get('tools')
    if (not isinstance(tools, dict) or 'tools_available' in result
            or not all(isinstance(name, str) and (path is None or isinstance(path, str))
                       for name, path in tools.items())):
        return result
    result['tools_available'] = {name: bool(path) for name, path in tools.items()}
    del result['tools']
    return result


def compact_migration_feedback(item, bounded, binding, source_hashes):
    """Actor-only semantic fallback; the complete check/history stays untouched."""
    if (binding is None or item.get('profile') not in PROFILES or item.get('ok') is not True
            or type(item.get('exit_code')) is not int or item['exit_code'] != 0
            or item.get('timed_out') is not False or item.get('cancelled') is not False):
        return bounded, False
    result = dict(bounded)
    if item['profile'] == 'sqlite_migrate':
        proof = item.get('migration_proof')
        fields = ('name', 'type', 'not_null', 'primary_key')
        if (not isinstance(proof, dict) or set(proof) != {'data_id', 'base_version',
                'input_sha256', 'sql_sha256', 'runner_sha256', 'candidate'}
                or proof['data_id'] != binding['data_id']
                or proof['base_version'] != binding['current']['user_version']
                or proof['input_sha256'] != binding['current']['sha256']
                or proof['sql_sha256'] != source_hashes.get(item.get('path'))):
            return bounded, False
        candidate = proof['candidate']
        if (not isinstance(candidate, dict) or set(candidate) !=
                {'sha256', 'size', 'user_version', 'schema_sha256', 'tables'}
                or candidate['user_version'] != proof['base_version'] + 1
                or not isinstance(candidate['tables'], list)
                or not all(isinstance(table, dict) and set(table) == {'name', 'row_count', 'columns'}
                    and isinstance(table['columns'], list)
                    and all(isinstance(column, dict) and set(column) == set(fields)
                            for column in table['columns']) for table in candidate['tables'])):
            return bounded, False
        try:
            observed = json.loads(item.get('stdout', ''))
        except (ValueError, TypeError):
            return bounded, False
        if observed != {'ok': True, 'input_sha256': proof['input_sha256'],
                'sql_sha256': proof['sql_sha256'], 'output_sha256': candidate['sha256'],
                'user_version': candidate['user_version']}:
            return bounded, False
        # Input data/version and SQL hash are already present exactly once in
        # the full selected_data and source_sha256 dictionaries. References do
        # not grant authority; constructor/check/commit still validate the host.
        result['migration_proof'] = {
            'input_ref': 'sqlite_migration.selected_data',
            'sql_sha256_ref': 'source_sha256[' + json.dumps(item['path']) + ']',
            'runner_sha256': proof['runner_sha256'],
            'candidate': {key: candidate[key] for key in
                          ('sha256', 'size', 'user_version', 'schema_sha256')},
            'table_fields': ['name', 'row_count', 'columns'],
            'column_fields': list(fields),
            'tables': [[table['name'], table['row_count'],
                        [[column[key] for key in fields] for column in table['columns']]]
                       for table in candidate['tables']]}
        base_tables = binding['current'].get('tables')
        if isinstance(base_tables, list) and len(base_tables) == len(candidate['tables']):
            additions = {}
            for index, (base, table) in enumerate(zip(base_tables, candidate['tables'])):
                if (not isinstance(base, dict) or set(base) != {'name', 'row_count', 'columns'}
                        or not isinstance(base['columns'], list)
                        or base['name'] != table['name'] or base['row_count'] != table['row_count']
                        or table['columns'][:len(base['columns'])] != base['columns']):
                    break
                if len(table['columns']) > len(base['columns']):
                    additions[str(index)] = table['columns'][len(base['columns']):]
            else:
                # An exact schema prefix and unchanged table/row identities can
                # be represented losslessly by the existing full input schema.
                result['migration_proof'].pop('column_fields')
                result['migration_proof'].pop('table_fields')
                result['migration_proof'].pop('tables')
                result['migration_proof']['tables_ref'] = 'sqlite_migration.selected_data.current.tables'
                result['migration_proof']['append_columns'] = additions
        # The successful runner JSON is a byte-proven duplicate of these same
        # identities/outcome. Its raw bytes remain in the original feedback.
        for key in list(result):
            if key == 'stdout' or key.startswith('stdout_'):
                del result[key]
        result['stdout_ref'] = 'migration_proof'
    elif item['profile'] == 'node_test':
        output = item.get('stdout', '')
        if not isinstance(output, str):
            return bounded, False
        counts = {}
        for key in ('tests', 'suites', 'pass', 'fail', 'cancelled', 'skipped', 'todo'):
            # Node's TAP and default spec reporters use different fixed marks.
            matches = re.findall(r'^(?:# |ℹ )' + key + r' ([0-9]+)\s*$', output, re.M)
            if len(matches) != 1:
                return bounded, False
            counts[key] = int(matches[0])
        if (counts['tests'] <= 0 or counts['fail'] != 0 or counts['cancelled'] != 0
                or counts['pass'] + counts['skipped'] + counts['todo'] != counts['tests']):
            return bounded, False
        for key in ('stdout', 'stdout_omitted_bytes', 'stdout_same_as_sha256'):
            result.pop(key, None)
        result['stdout_counts'] = counts
        result['stdout_sha256'] = hashlib.sha256(output.encode()).hexdigest()
    elif item['profile'] == 'python_test':
        output = item.get('stderr')
        if not isinstance(output, str) or item.get('stdout') != '':
            return bounded, False
        # Only the complete successful stdlib verbose report has this view.
        # Unknown output, skips, subtests and failures retain their excerpts.
        match = re.fullmatch(
            r'((?:test_[A-Za-z0-9_]+ \([^\r\n]+\) \.\.\. ok\n)+)'
            r'\n-{70}\nRan ([1-9][0-9]*) tests? in ([0-9]+(?:\.[0-9]+)?)s\n\nOK\n', output)
        if (match is None or len(match[2]) > 9 or int(match[2]) != len(match[1].splitlines())
                or not math.isfinite(float(match[3]))):
            return bounded, False
        for key in ('stderr', 'stderr_omitted_bytes', 'stderr_same_as_sha256'):
            result.pop(key, None)
        result['stderr_counts'] = {'tests': int(match[2]), 'pass': int(match[2]), 'skipped': 0}
        result['stderr_raw_bytes'] = len(output.encode())
        result['stderr_sha256'] = hashlib.sha256(output.encode()).hexdigest()
    for key, value in SUCCESS_FEEDBACK_DEFAULTS.items():
        if key in result and type(result[key]) is type(value) and result[key] == value:
            del result[key]
    return result, True



_SUMMARIES = {
    # Every "test result:" line of the Rust harness (unit and integration crates).
    'rust_test': (r'test result: \w+\. (\d+) passed; (\d+) failed', None),
    'cargo_test': (r'test result: \w+\. (\d+) passed; (\d+) failed', None),
    # unittest: "Ran N tests" then "OK" or "FAILED (failures=a, errors=b)".
    'python_test': (r'^Ran (\d+) tests?\b', r'^FAILED \(([^)]*)\)'),
    # node:test spec reporter (ℹ) or TAP (#).
    'node_test': (r'^[ℹ#] tests (\d+)$', r'^[ℹ#] fail (\d+)$'),
}


def test_evidence(profile, output):
    """(tests run, tests failed) read from the runner's own summary, or None when there is none.

    A test check is evidence only when its runner says how many tests ran. Exit code 0 with no
    summary is not a pass: on 2026-10-19 a suite whose setup never finished exited 0 through a
    forced process.exit(0) with empty output, and the host counted it as passing (LEARNINGS).
    """
    import re as _re
    count, failed = _SUMMARIES.get(profile, (None, None))
    if count is None:
        return None
    text = output or ''
    if profile in ('rust_test', 'cargo_test'):
        rows = _re.findall(count, text)
        return (sum(int(a) for a, _ in rows), sum(int(b) for _, b in rows)) if rows else None
    runs = _re.findall(count, text, _re.M)
    if not runs:
        return None
    total = sum(int(n) for n in runs)
    if profile == 'python_test':
        failures = _re.findall(failed, text, _re.M)
        bad = sum(int(n) for f in failures for n in _re.findall(r'(?:failures|errors)=(\d+)', f))
        return total, bad
    fails = _re.findall(failed, text, _re.M)
    return total, sum(int(n) for n in fails) if fails else total and 0


TEST_EVIDENCE_NOTE = ('The test run printed no summary of executed tests, so it proves nothing. A test check '
                      'must run the tests to completion and report them: no early exit, nothing that '
                      'waits for a resource the sandbox does not provide.')


def guard_test_result(profile, result):
    """A passing test check must show the runner's summary: tests ran, none failed."""
    if not str(profile).endswith('_test') or not result.get('ok'):
        return result
    evidence = test_evidence(profile, str(result.get('stdout', '')) + str(result.get('stderr', '')))
    if evidence is None:
        return {**result, 'ok': False, 'reason': 'no_test_summary'}
    ran, failed = evidence
    if ran == 0:
        return {**result, 'ok': False, 'reason': 'no_tests_executed'}
    if failed:
        return {**result, 'ok': False, 'reason': 'tests_failed_despite_exit_0'}
    return result

class DeveloperJob:
    def __init__(self, workspace, contract, model, generator=generate_plan, notify=None, prepared_support=None,
                 reviewer=generate_review, migration_binding=None):
        self.workspace, self.contract, self.model = workspace, contract, model
        self.generator, self.notify = generator, notify
        self.reviewer = reviewer
        self.review_report, self.review_status = None, 'not_started'
        self._review_attempt = None  # Current job only; never restored from receipts/history.
        self._review_reconsidered = set()  # One opportunity per unchanged base input, job-local.
        self._review_reconsideration_completed = set()  # Valid completed verdicts only, never pending/timeout.
        self._completed_check_batches = {}  # Job-local progress observations, never artifact/cache proof.
        self.cancel = asyncio.Event()
        self.started = time.monotonic()
        self.deadline = self.started + min(contract.get('limit_s', DEVELOPER_LIMIT_S), DEVELOPER_LIMIT_S)
        self.history, self.feedback = [], []
        self.progress_observer = None
        self._progress = {'phase': 'preparing', 'round': 0, 'round_limit': MAX_ROUNDS,
                          'output_bytes': 0, 'thinking_bytes': 0, 'checks_started': 0,
                          'checks_completed': 0, 'checks_passed': 0, 'checks_failed': 0}
        self._phase_at = self._last_event = self.started
        self._last_fragment = None
        self._progress_emitted_at = None
        self._stream_previous = {'outputbytes': 0, 'thinkingbytes': 0}
        self._host_context_prerequisites = None
        self.support = None
        # Only the authenticated host receipt resolver supplies this argument.
        # Model plans and caller metadata never identify a prepared host tool.
        self.prepared_support = prepared_support
        self.migration_binding = None
        self._migration_stage = None
        self._migration_ready = False
        self.migration_result = None
        if migration_binding is not None:
            if contract.get('needs_migration') is not True:
                raise ValueError('migration_not_requested')
            self.migration_binding = copy.deepcopy(migration_binding)
            self.validate_migration_binding()
        elif contract.get('needs_migration') is True:
            raise ValueError('copied_data_selection_required')
        self.source_readonly = (contract.get('source_readonly') is True
                                and contract.get('runtime') in ('node', 'python'))
        if self.source_readonly:
            snapshot = self.source_snapshot()
            if not any(text.strip() for text in snapshot.values()):
                raise ValueError('source_verification_sources_required')
            if self.migration_binding is not None and not snapshot.get('migration.sql', '').strip():
                raise ValueError('source_verification_sql_required')
        if prepared_support is not None:
            self.prepare_support()
        else:
            # An imported project has no ancestor job receipt. Recognize only
            # the exact current host tool before admission builds its context.
            self.prepare_support(imported_only=True)

    def validate_migration_binding(self):
        """Only the authenticated host resolver supplies copied-data identity."""
        binding = self.migration_binding
        if (not isinstance(binding, dict) or set(binding) !=
                {'data_id', 'generation', 'original_sha256', 'current'}):
            raise ValueError('invalid_migration_binding')
        actual = self.workspace.data_store().inspect(binding['data_id'])
        if {key: actual[key] for key in binding} != binding:
            raise ValueError('copied_data_changed')

    def close_migration(self):
        stage, self._migration_stage = self._migration_stage, None
        self._migration_ready = False
        if stage is not None:
            self.workspace.discard_migration(stage)

    def commit_migration(self):
        """Runtime final phase, after reviewed sources were byte-verified/uploaded."""
        if self.migration_binding is None:
            return None
        if self.migration_result is not None:
            return copy.deepcopy(self.migration_result)
        if not self._migration_ready or self._migration_stage is None:
            raise ValueError('migration_not_verified')
        if self.cancel.is_set():
            raise DataError('cancelled')
        self.validate_migration_binding()
        if self.current_review() is None:
            raise ValueError('review_source_changed')
        try:
            result = self.workspace.promote_migration(self._migration_stage, cancel_event=self.cancel)
        except DataError as error:
            if str(error) != 'receipt_publication_failed':
                raise
            try:
                result = self.workspace.recover_migration_promotion(self._migration_stage)
            except DataError:
                observed = self.workspace.data_store().inspect(self.migration_binding['data_id'])
                candidate = self._migration_stage['proof']['candidate']
                if (observed['generation'] == self.migration_binding['generation'] + 1
                        and observed['current']['sha256'] == candidate['sha256']):
                    self.migration_result = {**observed, 'publication_pending': True}
                raise
        self.migration_result = result
        return copy.deepcopy(result)

    def prepare_support(self, *, imported_only=False):
        """Seed empty projects or recognize an exact imported graphical Rust tool."""
        if self.prepared_support is not None and self.contract['runtime'] != 'rust':
            raise ValueError('host_support_runtime_mismatch')
        if (self.prepared_support is None and
                (self.contract['runtime'] != 'rust' or not self.contract.get('needs_launch'))):
            return
        paths = self.workspace.list_files()
        if self.prepared_support is None:
            if paths and not any(row['path'] == 'earendel_macos.rs' for row in paths):
                return
            if imported_only and not paths:
                return
        original = (Path(__file__).parent / 'developer-support' / 'earendel_macos.rs').read_bytes()
        # SDK self-tests stay in the authoritative tool source. The application
        # test executable must count only tests supplied for that application.
        payload = original.split(b'#[cfg(test)]\nmod tests {', 1)[0].decode('utf-8')
        definition = {'path': 'earendel_macos.rs',
            'source_sha256': hashlib.sha256(original).hexdigest(),
            'workspace_sha256': hashlib.sha256(payload.encode()).hexdigest(),
            'api': '''Use mod earendel_macos; use earendel_macos::{Application,Canvas,Color,Key};
impl Application for YourState: fn render(&mut self, canvas:&Canvas)->() required;
fn tick(&mut self, elapsed_seconds:f64)->() and fn key(&mut self,key:Key)->() optional.
tick receives the elapsed DELTA for this frame (0..0.25 seconds), not total time.
Key callbacks run on the main thread as events; several key callbacks may occur
before the next tick. The application owns coherent pending input state; a key
callback does not imply a tick.
Accumulate delta in application state for slower timed actions. Canvas is only
available in render; store application dimensions/state needed by tick or key.
Keep state and drawing coordinate units consistent. Tests must call actual
application methods, including repeated small deltas, rather than copied logic.
Canvas fields width:f64,height:f64. Origin top-left. Methods clear(Color),
rect(x:f64,y:f64,width:f64,height:f64,Color),
text(x:f64,y:f64,size:f64,value:&str,Color). Color::rgb(f64,f64,f64),
Color::rgba(f64,f64,f64,f64), components 0..1.
Key enum Up,Down,Left,Right,W,A,S,D,Space,R,Escape,Enter,Tab,Backspace,Digit(u8)
(PartialEq,Clone,Copy; Digit(n) is the number key n).
earendel_macos::local_time()->LocalTime{year:i32,month,day,hour,minute,second,weekday:u32}
is the Mac's local time (time zone applied); SystemTime alone is UTC.
earendel_macos::random_seed()->u64 differs on every call and run: seed random choices with it.
earendel_macos::data_dir(app_name:&str)->Result<PathBuf,String> is ~/Library/Application
Support/<app_name>, created: keep saved data there. Opened from the Finder the app starts
in "/", so relative paths never save. Pass the data path into state; tests pass
earendel_macos::test_dir(label)->PathBuf, a new empty folder per call, never data_dir.
earendel_macos::run(title:&str,width:f64,height:f64,state:impl Application+'static)
->Result<(),String>. Timer ~60Hz; window resizable; Escape/close ends the loop.
Screen reading (main display, needs macOS Screen Recording permission):
earendel_macos::ScreenSampler::start(max_width:usize,max_height:usize,
interval_seconds:f64)->ScreenSampler captures on a background thread, never
blocking tick/render; sizes 1..=1024, interval 0.1..=10 s. Store it in state.
sampler.latest()->Option<Result<ScreenSample,String>> takes the newest result
(None if nothing new since the previous call); Err text explains a missing
permission, show it in the window. ScreenSample{width:usize,height:usize,
pixels:Vec<[u8;3]>} row-major from top-left, RGB 0..=255; get(x,y)->Option<[u8;3]>.
earendel_macos::capture_screen(max_width,max_height)->Result<ScreenSample,String>
is the blocking single capture (100-400 ms): never call it from tick or render.
Put pixel analysis in pure functions over &[[u8;3]] and unit test them with
synthetic pixels; tests must not start a sampler or capture the screen.
ScreenSampler is not Clone/Copy/Default/Debug/PartialEq: never derive those on
a struct holding it. Pattern: field sampler:Option<ScreenSampler> (None in tests);
main: App{sampler:Some(ScreenSampler::start(160,100,0.5)),..}; in tick:
match self.sampler.as_ref().and_then(|s| s.latest()) { Some(Ok(sample)) =>
analyze &sample.pixels, Some(Err(text)) => store text, None => keep values }.
This immutable prepared tool contains no game logic or application tests.'''}
        if self.prepared_support is not None:
            receipt = self.prepared_support
            keys = ('path', 'source_sha256', 'workspace_sha256')
            if not isinstance(receipt, dict) or set(receipt) != set(keys):
                raise ValueError('host_support_receipt_invalid')
            if receipt['path'] != definition['path'] or receipt['source_sha256'] != definition['source_sha256']:
                raise ValueError('host_support_version_unavailable')
            if receipt['workspace_sha256'] != definition['workspace_sha256']:
                raise ValueError('host_support_receipt_invalid')
            actual = self.workspace.read_file(definition['path']).encode()
            if hashlib.sha256(actual).hexdigest() != receipt['workspace_sha256']:
                raise ValueError('host_support_changed')
        else:
            if paths:
                # Neither caller metadata nor a filename grants host-tool
                # identity. Keep different versions as ordinary source; never
                # replace, truncate or silently trust imported tool bytes.
                if self.workspace.read_file(definition['path']).encode() != payload.encode():
                    return
            else:
                self.workspace.write_file(definition['path'], payload)
        self.support = definition

    def progress_snapshot(self, now=None):
        now = time.monotonic() if now is None else now
        age = lambda when: min(3600000, max(0, int((now - when) * 1000)))
        return clean_job_progress({**self._progress, 'phase_elapsed_ms': age(self._phase_at),
            'last_event_age_ms': age(self._last_event),
            'last_fragment_age_ms': None if self._last_fragment is None else age(self._last_fragment)})

    def progress_event(self, phase=None, *, force=True, **counts):
        now = time.monotonic()
        if phase is not None:
            self._progress['phase'] = phase
            self._phase_at = now
        self._progress.update(counts)
        self._last_event = now
        if (self.progress_observer and (force or self._progress_emitted_at is None
                or now - self._progress_emitted_at >= 1)):
            # Observability is never allowed to change generation/check outcomes.
            try:
                self.progress_observer(self.progress_snapshot(now))
            except Exception:
                pass
            self._progress_emitted_at = now

    def stream_progress(self, value):
        changed = False
        for source, target in (('outputbytes', 'output_bytes'), ('thinkingbytes', 'thinking_bytes')):
            current = value.get(source)
            if type(current) is int and self._stream_previous[source] <= current <= MAX_PLAN_BYTES:
                delta = current - self._stream_previous[source]
                self._progress[target] += delta
                self._stream_previous[source] = current
                changed = changed or delta > 0
        if changed:
            self._last_fragment = time.monotonic()
            self.progress_event(force=False)

    async def phase(self, value):
        if self.notify:
            await self.notify(value)

    def remaining(self):
        if self.cancel.is_set():
            raise asyncio.CancelledError()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('developer_deadline')
        return remaining

    def source_snapshot(self):
        snapshot = {}
        for entry in self.workspace.list_files():
            path = entry['path'] if isinstance(entry, dict) else entry
            if path.startswith('build/') or path.startswith('target/'):
                continue
            if self.support and path == self.support['path']:
                actual = self.workspace.read_file(path).encode()
                if hashlib.sha256(actual).hexdigest() != self.support['workspace_sha256']:
                    raise ValueError('host_support_changed')
                continue
            snapshot[path] = self.workspace.read_file(path)
        return snapshot

    def review_messages(self):
        # Bind both immutable prepared bytes and the authoritative host SDK
        # version; the API description alone never certifies that identity.
        if self.support:
            original = (Path(__file__).parent / 'developer-support' / 'earendel_macos.rs').read_bytes()
            if hashlib.sha256(original).hexdigest() != self.support['source_sha256']:
                raise ValueError('host_support_changed')
        return build_review_messages(self.contract['request'], self.contract['runtime'],
                                     self.contract['role'], self.source_snapshot(), self.support,
                                     **({'selected_data': self.migration_binding,
                                         'migration_environment': SQLITE_MIGRATION_SPEC}
                                        if self.migration_binding is not None else {}))

    def current_review(self):
        if self.review_report is None:
            return None
        current = decode_context(self.review_messages()[1]['content'])
        if current['review_fingerprint'] != self.review_report['review_fingerprint']:
            self.review_report, self.review_status = None, 'not_started'
            return None
        return self.review_report

    def review_identity(self, messages):
        """Exact critic input and fixed review settings, without actor/timing noise."""
        value = {'model': self.model, 'response_profile': 'review', 'think': False,
                 'temperature': 0, 'num_ctx': 262144, 'schema': review_schema(PLAN_SCHEMA),
                 'messages': messages}
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
            separators=(',', ':')).encode()).hexdigest()

    def check_identity(self):
        resolver = getattr(self.workspace, 'check_identity', None)
        rows = []
        for row in self.feedback:
            if 'profile' not in row:
                continue
            identity = (resolver(row['profile'], row.get('path', '')) if callable(resolver)
                        else (row['profile'], row.get('path', '')))
            # Actual host command identity keeps entrypoint aliases equivalent.
            # JSON also orders valid command tuples alongside raw rejected paths.
            rows.append((json.dumps(identity, sort_keys=True), row.get('ok'), row.get('exit_code'),
                         bool(row.get('timed_out')), bool(row.get('cancelled'))))
        return sorted(rows)

    def review_no_progress(self):
        report, previous = self.current_review(), self._review_attempt
        return bool(report is not None and not report['finish'] and previous is not None
                    and previous['report'] is report and previous['reviewer'] is self.reviewer
                    and previous['identity'] == self.review_identity(self.review_messages())
                    and previous['checks'] == self.check_identity())

    def review_repair_required(self):
        """A completed unresolved contestation leaves repair, not another empty completion."""
        return bool(not self.source_readonly and self.review_status == 'concern'
                    and self.review_no_progress()
                    and self._review_attempt['identity'] in self._review_reconsideration_completed)

    def reconsideration(self, actor_summary):
        """A changed, bounded response requests inspection; it never grants PASS."""
        previous = self._review_attempt
        if previous is None or not isinstance(actor_summary, str) or not actor_summary.strip():
            return None
        try:
            payload = actor_summary.encode()
        except UnicodeError:
            return None
        identity = previous['identity']
        digest = hashlib.sha256(payload).hexdigest()
        if (len(payload) > RECONSIDERATION_BYTES or identity in self._review_reconsidered
                or digest == previous.get('actor_summary_sha256')
                or actor_summary == previous['report']['summary']):
            return None
        # Consume before constructing/calling the critic. Timeout, Stop or an
        # invalid response cannot reopen the same unchanged project's allowance.
        self._review_reconsidered.add(identity)
        return {'prior_concern': previous['report']['summary'],
                'actor_response': actor_summary, 'base_review_input_sha256': identity}

    async def wait_for_engine(self, limit):
        """True once the local engine answers again (a restart or an update stops it briefly)."""
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', 11434), 2)
                writer.write(b'GET /api/version HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n')
                await writer.drain()
                line = await asyncio.wait_for(reader.readline(), 2)
                writer.close()
                if b' 200 ' in line:
                    return True
            except (OSError, TimeoutError):
                pass
            await asyncio.sleep(2)
        return False

    async def generation(self, generator, messages):
        # A stream cut by an engine restart (0.2.10 native chat: Ollama updated itself during the
        # review of a correct program) is retried once, after the engine answers again.
        try:
            return await self._generation(generator, messages)
        except TimeoutError:
            raise  # an OSError subclass, with its own handling (act-now turn, deadline)
        except (ValueError, OSError) as error:
            reason = str(error) if isinstance(error, ValueError) else 'local_model_unreachable'
            if reason not in ('local_model_truncated', 'local_model_incomplete', 'local_model_failed',
                              'local_model_unreachable'):
                raise
            back = await self.wait_for_engine(min(180, max(0, self.remaining() - 60)))
            self.history.append({'phase': 'engine_retry', 'reason': reason, 'engine_back': back,
                                 'upstream_error': (getattr(error, 'metrics', None) or {}).get('upstream_error')})
            if not back:
                raise
        return await self._generation(generator, messages)

    async def _generation(self, generator, messages):
        remaining = self.remaining()
        if remaining <= 1:
            raise TimeoutError('developer_deadline')
        generation_timeout = min(getattr(self, 'generation_limit_s', GENERATION_LIMIT_S), remaining - 1)
        self._stream_previous = {'outputbytes': 0, 'thinkingbytes': 0}
        token = _STREAM_PROGRESS.set(self.stream_progress)
        try:
            async with asyncio.timeout(remaining):
                result = await generator(self.model, messages, timeout=generation_timeout)
        except TimeoutError as error:
            if generation_timeout < getattr(self, 'generation_limit_s', GENERATION_LIMIT_S):
                limited = TimeoutError('developer_deadline')
                limited.metrics = getattr(error, 'metrics', getattr(error.__cause__, 'metrics', {}))
                raise limited from error
            raise
        finally:
            _STREAM_PROGRESS.reset(token)
            self.progress_event(force=True)
        self.remaining()
        return result

    async def review(self, step, *, actor_summary=None, reconsideration=None):
        base_messages = self.review_messages()
        captured = decode_context(base_messages[1]['content'])
        identity, reviewer = self.review_identity(base_messages), self.reviewer
        messages = (with_reconsideration(base_messages, reconsideration)
                    if reconsideration is not None else base_messages)
        input_identity = self.review_identity(messages)
        self.review_status = 'pending'
        self.progress_event('review')
        await self.phase('Progetto: eseguo una review statica del comportamento.')
        plan, metrics = await self.generation(self.reviewer, messages)
        verdict = validate_review(plan, validator=validate_plan)
        actual_messages = self.review_messages()
        actual = decode_context(actual_messages[1]['content'])
        if (actual['review_fingerprint'] != captured['review_fingerprint']
                or self.review_identity(actual_messages) != identity or self.reviewer is not reviewer):
            raise ValueError('review_source_changed')
        self.review_report = {**verdict, 'model': self.model,
            **{key: captured[key] for key in ('review_fingerprint', 'source_fingerprint', 'request_sha256')},
            'summary_sha256': hashlib.sha256(verdict['summary'].encode()).hexdigest()}
        self.review_status = 'completed' if verdict['finish'] else 'concern'
        self._review_attempt = {'identity': identity, 'checks': self.check_identity(),
                                'report': self.review_report, 'reviewer': reviewer,
                                'actor_summary_sha256': hashlib.sha256((actor_summary or '').encode()).hexdigest()}
        if reconsideration is not None:
            self._review_reconsideration_completed.add(identity)
        self.history.append({'step': step, 'phase': 'review', 'scope': 'model_static_review',
                             **self.review_report, 'metrics': metrics,
                             'review_input_sha256': input_identity,
                             'base_review_input_sha256': identity,
                             **({'reconsideration': copy.deepcopy(reconsideration)}
                                if reconsideration is not None else {})})
        return verdict['finish']

    def context(self):
        self._host_context_prerequisites = None
        snapshot = self.source_snapshot()
        report = self.current_review()
        review_repair_required = self.review_repair_required()
        actual_prerequisites = copy.deepcopy(self.workspace.prerequisites())
        # Only this job's observed consecutive source failures count. A resume
        # receipt supplies feedback, not a fabricated history of rejected edits.
        missing_streak = 0
        for row in reversed(self.history):
            if row.get('phase') == 'generation':
                continue
            if (row.get('phase') == 'source' and row.get('ok') is False
                    and row.get('reason') == 'edit_source_missing'):
                missing_streak += 1
            else:
                break
        mandatory_profiles = {check['profile'] for check in self.mandatory_checks()}
        strategy = ({'repair_strategy': 'complete_files_after_repeated_missing_edit'}
                    if missing_streak >= 2 and snapshot and
                       any(isinstance(row.get('profile'), str) and
                           row['profile'] in mandatory_profiles and row.get('ok') is False
                           for row in self.feedback) else {})
        unchanged_streak = 0
        for row in reversed(self.history):
            if row.get('phase') == 'generation':
                continue
            if (row.get('phase') == 'source' and row.get('ok') is False
                    and row.get('reason') == 'source_change_required'):
                unchanged_streak += 1
            else:
                break
        if (unchanged_streak >= 2 and not self.source_readonly
                and any(text.strip() for text in snapshot.values())
                and (report is not None and not report['finish'] or any(isinstance(row.get('profile'), str)
                        and row['profile'] in mandatory_profiles and row.get('ok') is False
                        for row in self.feedback))):
            strategy = {'repair_strategy': 'complete_files_after_repeated_unchanged_source'}
        # Current-job host observations only; feedback resets after a valid
        # plan, and resume receipts must not invent a past plan rejection.
        if any(row.get('phase') == 'plan' and row.get('ok') is False
                and row.get('reason') == 'invalid_plan'
                and isinstance(row.get('plan_error'), dict)
                and row['plan_error'].get('reason') == 'duplicate_path'
                and isinstance(row['plan_error'].get('field'), str)
                and re.fullmatch(r'edits\[\d+\]\.path', row['plan_error']['field'])
                for row in self.history):
            strategy['repair_representation_xor'] = True
        rust = self.contract['runtime'] == 'rust'
        # Documentation for the first generation only: never a workspace seed,
        # application source, receipt field or substitute for application tests.
        example = ({'host_support_example': {
            'id': MACOS_API_EXAMPLE_ID,
            'purpose': 'API documentation only. Adapt callbacks to the requested application; '
                       'supply its own behavior tests. Drawing runs only in the GUI callback.',
            'code': MACOS_API_EXAMPLE}}
            if self.support and self.prepared_support is None and
               self.contract['runtime'] == 'rust' and self.contract.get('needs_launch') and
               not snapshot and not self.feedback and not self.history else {})
        diagnostic_caps = [(RUST_ERROR_SUMMARY_BYTES, cap) for cap in (8192, 4096, 1024)]
        if rust:
            # Preserve all source/brief/API bytes. Only diagnostics become more
            # compact, with raw hashes and explicit omitted-cause/byte counts.
            diagnostic_caps += [(cap, 1024) for cap in (4096, 2048, 1024, 512, 256)]
        # Try the established diagnostic reductions first. Only if every one
        # overflows, avoid duplicating the full late directive in required_action.
        attempts = [(False, False, False, summary_cap, cap) for summary_cap, cap in diagnostic_caps]
        attempts += [(True, False, False, summary_cap, cap) for summary_cap, cap in diagnostic_caps]
        # Structural fallback only after established reductions fail: JSON
        # whitespace carries no meaning. Binding remains in the full report and
        # history; actor context already carries the current source/request/SDK.
        attempts += [(True, True, compact_report, summary_cap, cap)
                     for compact_report in (False, True)
                     for summary_cap, cap in diagnostic_caps]
        # Last resort: the same explicit diagnostic/report excerpts, not source
        # or API truncation. Actual outputs and full model reports stay in history.
        attempts += [(True, True, True, 256, cap) for cap in (512, 256)]
        attempts = [(*attempt, False) for attempt in attempts]
        if self.migration_binding is not None:
            attempts += [(True, True, True, 256, cap, True) for cap in (512, 256)]
        for compact_action, compact_json, compact_report, summary_cap, cap, compact_feedback in attempts:
            compiler_errors = (rust_error_summary(self.feedback, self.workspace.root, summary_cap)
                               if rust else None)
            feedback, seen_outputs, success_defaults = [], set(), False
            for item in self.feedback:
                bounded = {k: v for k, v in item.items() if k not in ('stdout', 'stderr', 'artifacts', 'prerequisites')}
                for stream in ('stdout', 'stderr'):
                    payload = str(item.get(stream, '')).encode()
                    digest = hashlib.sha256(payload).hexdigest()
                    if payload and digest in seen_outputs:
                        bounded[stream] = ''
                        bounded[stream + '_same_as_sha256'] = digest
                        continue
                    if payload:
                        seen_outputs.add(digest)
                        bounded[stream + '_sha256'] = digest
                    bounded[stream] = (payload if len(payload) <= cap else
                        payload[:cap//2] + b'\n[output excerpt; middle omitted]\n' + payload[-cap//2:]).decode('utf-8', 'replace')
                    if len(payload) > cap:
                        bounded[stream + '_omitted_bytes'] = len(payload) - cap
                if compact_feedback:
                    bounded, compacted = compact_migration_feedback(item, bounded,
                        self.migration_binding, {path: hashlib.sha256(text.encode()).hexdigest()
                                                for path, text in snapshot.items()})
                    success_defaults = success_defaults or compacted
                feedback.append(bounded)
            failed = bool(self.feedback and any(not item.get('ok') for item in self.feedback))
            action = ('Correct the rejected plan using the observed feedback below. '
                      'No application source files are currently present. '
                      'Create the missing requested application sources and real behavior tests. '
                      'Do not edit nonexistent files or rewrite the prepared host support.' if failed and not snapshot else
                      'Repair the existing application: the previous attempt FAILED. Use the observed feedback below. '
                      'Fix every current compiler/test error below before claiming completion. '
                      'Do not repeat unchanged failing source. '
                      'Retain the original requested behavior and all existing unrelated files.' if failed else
                      'Implement the original requested application and real behavior tests.' if not feedback else
                      'All previous checks passed. Complete the requested behavior and request final verification.')
            if failed and snapshot and not strategy.get('repair_strategy'):
                action = ('Follow the user\'s explicit requested representation before general preferences. '
                          'Use complete application files for requested rewrites or coupled repairs; '
                          'use exact edits for local repairs. ' + action)
            if snapshot and any(item.get('profile') in PROFILES and item.get('ok') is False for item in feedback):
                action += ' Submit nonempty files or edits containing the actual repair.'
            if any(item.get('reason') == 'source_change_required' for item in feedback):
                action = ('Checks remain failed; submit an actual source repair addressing the observed errors. '
                          if any(item.get('profile') in PROFILES and item.get('ok') is False for item in feedback)
                          else 'The unfinished repair made no effective source change. Submit the actual repair. ') + action
            if any(item.get('reason') == 'unfinished_verification_no_progress' for item in feedback):
                action = ('These checks already passed on unchanged source. With finish:false, change source '
                          'or add a genuinely new check. If ready, finish:true requests fresh checks and review; '
                          'it is not acceptance. Complete the original requested behavior and meaningful tests.')
            missing = {item.get('profile') for item in feedback if item.get('reason') == 'missing_tests'}
            if missing:
                # The check names only the reason; say where the host looks for tests.
                where = {'python_test': 'Python tests are unittest files named test_*.py inside a tests/ '
                                        'directory (tests/test_<name>.py), not at the project root.',
                         'node_test': 'Node tests are files ending in .test.js, .test.cjs or .test.mjs.'}
                action = ' '.join(where[name] for name in sorted(missing) if name in where) + ' ' + action
            if any(item.get('reason') == 'edit_source_overlap' for item in feedback):
                action = ('Overlapping edits were rejected before any writes. Use the reported '
                          'original half-open UTF-8 byte spans and zero-based edit indices: '
                          'combine the containing block and its '
                          'inner fragments into ONE edit of the original block with all changes, '
                          'or supply the complete repaired file. ' + action)
            if any(item.get('reason') in ('edit_source_missing', 'edit_source_ambiguous') for item in feedback):
                action = ('The reported edit old literal does not match exactly once in the '
                          'current admitted source, despite a matching source version. Copy '
                          'an exact unique literal from the current source snapshot, including '
                          'braces and whitespace, or supply the complete repaired file. '
                          'Do not reuse a fragment from an earlier or predicted source. ' + action)
            if strategy.get('repair_strategy') == 'complete_files_after_repeated_missing_edit':
                action = ('Repeated missing-literal edits made no source progress. Supply the '
                          'complete current application file with the actual repair in files; '
                          'do not repeat an edit with a nonexistent old literal. ' + action)
            if strategy.get('repair_strategy') == 'complete_files_after_repeated_unchanged_source':
                action = ('Repeated proposals made no effective source changes while required checks '
                          'or the static concern remain unresolved. Supply the complete current application file with the actual '
                          'repair in files, without edits. Identical source is still rejected. ' + action)
            if failed:
                action += (' Compare expected/actual results and fixtures with the requested '
                           'behavior before changing logic; preserve correct behavior and meaningful tests.')
            model_review = None
            concern = report is not None and not report['finish']
            if concern:
                action = ('Build/test results below are real; the separate model static reviewer '
                          'raised the source-bound concern below, not an executed test failure. '
                          'Compare its claimed traces with the actual code and original request; '
                          'the reviewer may be mistaken. Repair concrete behavior defects and add '
                          'meaningful regression assertions without discarding correct logic or tests. '
                          'Named request techniques are required; use them for real. '
                          + action)
                if review_repair_required:
                    action += (' Independent reconsideration completed and the same source-bound concern remains '
                               'unresolved. Repair concrete defects against the request with changed source; '
                               'another unchanged completion cannot resolve it. Preserve correct behavior '
                               'and tests; do not make arbitrary changes merely to satisfy a critic.')
                elif not self.source_readonly:
                    action += (' With finish:false, submit nonempty files or edits with an effective source change. '
                               'If the concern is mistaken and no repair is needed, use finish:true and explain '
                               'the disagreement against the original request and actual source; the host '
                               'permits only bounded independent reconsideration, not a success claim.')
                model_review = dict(report)
                if compact_report:
                    model_review = {key: model_review[key] for key in
                        ('state', 'finish', 'summary', 'summary_sha256')}
                raw = model_review['summary'].encode()
                if len(raw) > cap:
                    model_review['summary'] = (raw[:cap//2] + b'\n[review excerpt; middle omitted]\n'
                                               + raw[-cap//2:]).decode('utf-8', 'replace')
                    model_review['summary_omitted_bytes'] = len(raw) - cap
            # Keep the unchanged project as a stable prefix for local inference.
            # Preserve every source byte; current errors and task remain recent.
            if self.source_readonly:
                action = SOURCE_VERIFICATION_ACTION
            context = json.dumps({'host_support': self.support, **example,
                **({'source_readonly': True} if self.source_readonly else {}),
                **({'sqlite_migration': {'selected_data': self.migration_binding,
                    'host_contract': SQLITE_MIGRATION_SPEC, 'source_path': 'migration.sql'}}
                   if self.migration_binding is not None else {}),
                'prerequisites': {**(compact_actor_prerequisites(actual_prerequisites)
                                    if compact_feedback else actual_prerequisites),
                    **({'frontend_preview': NODE_PREVIEW_SPEC} if self.contract['runtime'] == 'node' else {})},
                'request': self.contract['request'], 'runtime': self.contract['runtime'],
                'role': self.contract['role'], 'source': snapshot,
                'source_sha256': {path: hashlib.sha256(text.encode()).hexdigest() for path, text in snapshot.items()},
                'iteration': 1 + max((row.get('step', 0) for row in self.history), default=0),
                'task_phase': 'repair' if failed or concern else 'implement' if not feedback else 'verify', **strategy,
                **({'review_repair_required': True} if review_repair_required else {}),
                **({'required_action': 'Follow current_task below.' if compact_action else action}
                   if not compact_feedback else {}),
                'compiler_errors': compiler_errors, 'last_feedback': feedback,
                **({'last_feedback_success_defaults': SUCCESS_FEEDBACK_DEFAULTS}
                   if success_defaults else {}),
                **({'model_review': model_review} if concern else {}),
                'current_task': action}, ensure_ascii=False,
                **({'separators': (',', ':')} if compact_json else {}))
            messages = [{'role': 'system', 'content': actor_instruction(self.contract['runtime'])},
                        {'role': 'user', 'content': context}]
            if len(json.dumps(messages, ensure_ascii=False).encode()) <= CONTEXT_BYTES:
                if compact_feedback:
                    self._host_context_prerequisites = copy.deepcopy(actual_prerequisites)
                return messages
        if (self.contract['runtime'] in ('node', 'python') and self.support is None
                and actor_instruction(self.contract['runtime']) == NON_RUST_INSTRUCTION):
            # Do not select convenient source fragments. A final known-runtime
            # representation retains every file, request and check outcome.
            # Repeated protocol prose/escaping and inapplicable host facts are
            # reduced; exact host metadata/proofs stay in provenance/history.
            compact = json.loads(context)
            compact['prerequisites'] = compact_actor_prerequisites(actual_prerequisites)
            sdk = compact['prerequisites'].get('sdk')
            if ('sdk' in compact['prerequisites'] and 'sdk_available' not in compact['prerequisites']
                    and (sdk is None or isinstance(sdk, str))):
                # Like executable paths, SDK paths are host selections, not
                # model inputs/authority. Keep the exact path in provenance.
                compact['prerequisites']['sdk_available'] = bool(sdk)
                del compact['prerequisites']['sdk']
            compact['prerequisites'] = non_rust_context_prerequisites(compact['prerequisites'])
            for original, row in zip(self.feedback, compact['last_feedback']):
                if (original.get('profile') not in ('python_test', 'python_check')
                        or original.get('ok') is not False or 'stderr_same_as_sha256' in row):
                    continue
                summary = python_traceback_summary(str(original.get('stderr', '')), self.workspace.root)
                locations = [location for error in summary['errors'] for location in error['locations']]
                # Only ordinary tracebacks referring to the admitted source
                # become cause projections. Unknown formats retain raw excerpts.
                if summary['fallback'] or not locations or any(not error['locations'] for error in summary['errors']) or any(
                        location.rsplit(':', 1)[0] not in snapshot or
                        int(location.rsplit(':', 1)[1]) > len(snapshot[location.rsplit(':', 1)[0]].splitlines())
                        for location in locations):
                    continue
                row.pop('stderr', None)
                row.pop('stderr_omitted_bytes', None)
                row['stderr_causes'] = [[error['exception'], error['locations']] for error in summary['errors']]
                row['stderr_tracebacks'] = summary['parsed']
                row['stderr_omitted_causes'] = summary['omitted']
                row['stderr_raw_bytes'] = summary['raw_bytes']
            if self.contract['runtime'] == 'node':
                compact['prerequisites']['frontend_preview'] = COMPACT_NODE_PREVIEW_SPEC
            if self.migration_binding is not None:
                compact['sqlite_migration']['host_contract'] = COMPACT_SQLITE_MIGRATION_SPEC
                for row in compact['last_feedback']:
                    proof = row.get('migration_proof')
                    if (row.get('profile') == 'sqlite_migrate' and isinstance(proof, dict)
                            and proof.get('input_ref') == 'sqlite_migration.selected_data'
                            and proof.get('tables_ref') == 'sqlite_migration.selected_data.current.tables'
                            and set(proof) == {'input_ref', 'sql_sha256_ref', 'runner_sha256',
                                               'candidate', 'tables_ref', 'append_columns'}):
                        # This view only follows compact_migration_feedback's
                        # successful source/input/output validation. Full proof
                        # hashes remain in untouched host feedback/history and
                        # govern promotion. The actor needs the actual schema
                        # outcome, not repeated cryptographic receipt fields.
                        row['migration_proof'] = {
                            'host_checked_proof_sha256': hashlib.sha256(json.dumps(
                                proof, ensure_ascii=False, sort_keys=True,
                                separators=(',', ':')).encode()).hexdigest(),
                            'candidate_user_version': proof['candidate']['user_version'],
                            'tables_ref': proof['tables_ref'],
                            'append_columns': proof['append_columns']}
            if not self.source_readonly and failed and not concern and all('profile' in item or
                    item.get('reason') in ('invalid_plan', 'source_change_required', 'unfinished_verification_no_progress')
                    for item in self.feedback):
                # This generic repair directive repeats rules already in
                # the concise system contract. Special edit/source/review
                # diagnoses keep their full specific current_task unchanged.
                compact['current_task'] = ('Repair last_feedback failures with source changes; compare fixtures '
                    'to request. Preserve correct behavior/tests/unrelated files.')
                if any(item.get('reason') == 'invalid_plan' for item in self.feedback):
                    compact['current_task'] = ('Repair failed checks and plan_error; preserve behavior/tests/unrelated files.')
                if any(item.get('reason') == 'source_change_required' for item in self.feedback):
                    # An unchanged repair has no edit-location advice to retain.
                    # Keep its failure and every check in feedback; reduce only
                    # repeated prose, never sources, diagnostics or the guard.
                    compact['current_task'] = ('Checks remain failed; submit an actual source repair addressing '
                        'observed errors and any plan_error. Compare fixtures to request; '
                        'preserve correct behavior, meaningful tests and unrelated files.')
                if any(item.get('reason') == 'unfinished_verification_no_progress' for item in self.feedback):
                    compact['current_task'] = ('Checks already passed: finish:false changes source or adds new checks; '
                        'finish:true requests fresh checks/review. Complete requested behavior/tests.')
            if not self.source_readonly and concern and not failed and self.feedback and all('profile' in item for item in self.feedback):
                # Preserve the source-bound critic and real passed checks. Only
                # repeated protocol prose becomes concise; disagreement still
                # requires the existing bounded independent reconsideration.
                compact['current_task'] = (
                    'Reconsideration unresolved. Repair concrete defects with changed source; preserve correct behavior/tests.'
                    if review_repair_required else
                    'Checks passed. Trace possibly mistaken static concern against source/request; '
                    'finish:false changes source; finish:true explains disagreement.')
            messages = [{'role': 'system', 'content':
                         COMPACT_NON_RUST_INSTRUCTION + CONTEXT_FRAME_INSTRUCTION},
                        {'role': 'user', 'content': framed_context(compact)}]
            # Count the decoded content sent to the model, including an explicit
            # role/template allowance. Outer HTTP JSON escape bytes are transport,
            # not prompt text. This is not a tokenizer or a token-fit claim.
            if context_size(messages) <= CONTEXT_BYTES:
                self._host_context_prerequisites = copy.deepcopy(actual_prerequisites)
                return messages
        raise ValueError('project_context_too_large')

    def mandatory_checks(self):
        runtime = self.contract['runtime']
        if runtime == 'rust':
            paths = [x['path'] if isinstance(x, dict) else x for x in self.workspace.list_files()]
            checks = ([{'profile': 'rust_build', 'path': 'main.rs'}, {'profile': 'rust_test', 'path': 'main.rs'}]
                      if 'main.rs' in paths or 'Cargo.toml' not in paths else
                      [{'profile': 'cargo_build', 'path': ''}, {'profile': 'cargo_test', 'path': ''}])
        elif runtime == 'python':
            checks = [{'profile': 'python_check', 'path': ''}, {'profile': 'python_test', 'path': ''}]
        else:
            paths = [row['path'] for row in self.workspace.list_files()
                     if row['path'].endswith(('.js', '.mjs', '.cjs'))]
            checks = ([{'profile': 'node_check', 'path': path} for path in paths or ['main.js']]
                      + [{'profile': 'node_test', 'path': ''}])
        if self.migration_binding is not None:
            checks.append({'profile': 'sqlite_migrate', 'path': 'migration.sql'})
        return checks

    async def check(self, check, remaining):
        if check['profile'] != 'sqlite_migrate':
            return await self.workspace.run(check['profile'], check['path'],
                cancel_event=self.cancel, timeout=min(120, remaining))
        if self.migration_binding is None:
            raise ValueError('copied_data_selection_required')
        self.validate_migration_binding()
        self.close_migration()
        stage = await self.workspace.stage_migration(self.migration_binding['data_id'],
            self.migration_binding['current']['user_version'], 'migration.sql',
            cancel_event=self.cancel, timeout=min(30, remaining))
        if not stage.get('ok'):
            return stage
        self._migration_stage = stage
        # Only inert metadata goes to the model, history and receipt. The
        # stage capability and private filesystem paths remain host-only.
        return {**stage['execution'], 'migration_proof': copy.deepcopy(stage['proof']),
                'promoted': False}

    def verification_binding(self):
        # Migration staging has its own mutable data lifecycle. Do not suppress
        # its checks using source-only observations; readonly requests also keep
        # their established verification flow.
        if self.source_readonly or self.migration_binding is not None:
            return None
        source = self.source_snapshot()
        if self.support:
            original = (Path(__file__).parent / 'developer-support' / 'earendel_macos.rs').read_bytes()
            if hashlib.sha256(original).hexdigest() != self.support['source_sha256']:
                raise ValueError('host_support_changed')
        binding = {'source': {path: hashlib.sha256(text.encode()).hexdigest()
                              for path, text in source.items()},
                   'request': self.contract['request'], 'runtime': self.contract['runtime'],
                   'role': self.contract['role'], 'model': self.model,
                   'host_support': self.support, 'prerequisites': self.workspace.prerequisites()}
        return hashlib.sha256(json.dumps(binding, ensure_ascii=False, sort_keys=True,
            separators=(',', ':')).encode()).hexdigest()

    def canonical_check(self, check):
        resolver = getattr(self.workspace, 'check_identity', None)
        identity = (resolver(check['profile'], check['path']) if callable(resolver)
                    else (check['profile'], check['path']))
        return json.dumps(identity, sort_keys=True)

    async def run(self):
        try:
            self.prepare_support()
            for step in range(1, MAX_ROUNDS + 1):
                self.remaining()
                self.close_migration()
                self.progress_event('generation', round=step)
                await self.phase('Progetto: genero le modifiche.' if step == 1 else 'Progetto: correggo e verifico.')
                try:
                    plan, metrics = await self.generation(self.generator, self.context())
                    validate_plan(plan, migration_allowed=self.migration_binding is not None)
                except ValueError as error:
                    if str(error) in ('project_context_too_large', 'host_support_changed'):
                        raise
                    detail = ({'plan_error': error.plan_error} if hasattr(error, 'plan_error') else {})
                    retained_checks = [row for row in self.feedback if 'profile' in row]
                    self.feedback = [*retained_checks, {'ok': False, 'reason': str(error), **detail}]
                    self.history.append({'step': step, 'phase': 'plan', 'ok': False, 'reason': str(error), **detail,
                        'metrics': getattr(error, 'metrics', {}),
                        **({'host_context_prerequisites': copy.deepcopy(self._host_context_prerequisites)}
                           if self._host_context_prerequisites is not None else {})})
                    continue
                self.history.append({'step': step, 'phase': 'generation', 'metrics': metrics,
                    **({'host_context_prerequisites': copy.deepcopy(self._host_context_prerequisites)}
                       if self._host_context_prerequisites is not None else {})})
                try:
                    failed_checks = any('profile' in row and not row.get('ok') for row in self.feedback)
                    report = self.current_review()
                    unfinished_review_repair = (not plan['finish'] and report is not None
                                                and not report['finish'])
                    exhausted_review_repair = self.review_repair_required()
                    before_binding = self.verification_binding()
                    apply_plan_changes(self.workspace, plan, self.support,
                        migration_allowed=self.migration_binding is not None,
                        source_readonly=self.source_readonly,
                        require_source_change=not self.source_readonly and
                        (failed_checks or unfinished_review_repair or exhausted_review_repair) and
                        any(text.strip() for text in self.source_snapshot().values()))
                    # Model prose and immutable prepared support are not an
                    # application. Keep prior real feedback if creation is absent;
                    # never run missing-source checks to manufacture evidence.
                    if not any(text.strip() for text in self.source_snapshot().values()):
                        raise ValueError('source_creation_required')
                    # Applying validated files/edits first observes effective
                    # bytes, including identical files and no-op edits. A new
                    # canonical check remains useful work on unchanged source.
                    checks = [check for check in plan['checks'] if check['profile'] != 'sqlite_migrate'] + self.mandatory_checks()
                    binding = self.verification_binding()
                    identities = {self.canonical_check(check) for check in checks}
                    if (not plan['finish'] and binding is not None and binding == before_binding and identities
                            and identities <= self._completed_check_batches.get(binding, set())):
                        raise ValueError('unfinished_verification_no_progress')
                except (OSError, ValueError) as error:
                    detail = ({'plan_error': error.plan_error} if hasattr(error, 'plan_error') else {})
                    retained_checks = [row for row in self.feedback if 'profile' in row]
                    self.feedback = [*retained_checks, {'ok': False, 'reason': str(error), **detail}]
                    self.history.append({'step': step, 'phase': 'source', 'ok': False, 'reason': str(error), **detail})
                    continue
                self.feedback = []
                self.current_review()  # A changed path/byte/request/SDK invalidates the previous report.
                self.progress_event('check')
                await self.phase('Progetto: eseguo build e test.')
                # Run SQL once, last, against the final source snapshot. Caller
                # checks cannot select a different SQL file or data identity.
                if any(check['profile'] == 'sqlite_migrate' for check in plan['checks']) and self.migration_binding is None:
                    raise ValueError('copied_data_selection_required')
                checked = set()
                for check in checks:
                    identity = self.canonical_check(check)
                    if identity in checked:
                        continue
                    checked.add(identity)
                    remaining = self.remaining()
                    self.progress_event(checks_started=self._progress['checks_started'] + 1)
                    result = await self.check(check, remaining)
                    result = guard_test_result(check['profile'], result)
                    self.progress_event(checks_completed=self._progress['checks_completed'] + 1,
                        **{('checks_passed' if result.get('ok') else 'checks_failed'):
                            self._progress['checks_passed' if result.get('ok') else 'checks_failed'] + 1})
                    self.feedback.append({'profile': check['profile'], 'path': check['path'], **result})
                    self.history.append({'step': step, 'phase': 'check', 'profile': check['profile'],
                                         'path': check['path'], **result})
                    if self.cancel.is_set() or result.get('cancelled'):
                        raise asyncio.CancelledError()
                if (binding is not None and checked and self.remaining() > 0
                        and all(row.get('ok') and not row.get('timed_out')
                                and not row.get('cancelled') for row in self.feedback)
                        and binding == self.verification_binding()):
                    self._completed_check_batches.setdefault(binding, set()).update(checked)
                if plan['finish'] and checks and all(x.get('ok') for x in self.feedback):
                    reconsideration = None
                    if self.review_no_progress():
                        reconsideration = self.reconsideration(plan['summary'])
                        # The actor may disagree with a mistaken critic. Preserve
                        # that response without forcing arbitrary edits or treating
                        # either model's prose as verified behavioral acceptance.
                        self.history.append({'step': step, 'phase': 'review_progress',
                            'scope': 'model_static_review', 'ok': False, 'reason': 'review_no_progress',
                            'review_input_sha256': self._review_attempt['identity'],
                            'actor_summary': plan['summary'],
                            'actor_summary_sha256': hashlib.sha256(plan['summary'].encode()).hexdigest(),
                            'reconsideration_requested': reconsideration is not None})
                        if reconsideration is None:
                            return {'ok': False, 'reason': 'review_no_progress', 'history': self.history,
                                    'review_status': self.review_status, 'model_review': self.review_report}
                    if not await self.review(step, actor_summary=plan['summary'], reconsideration=reconsideration):
                        continue
                    self.remaining()
                    if self.contract['runtime'] == 'rust' and self.contract.get('needs_launch'):
                        self.workspace.package_app()
                    self.progress_event('export')
                    await self.phase('Progetto: verifico gli artefatti.')
                    self.remaining()
                    if self.current_review() is None:
                        raise ValueError('review_source_changed')
                    payload = self.workspace.export_zip()
                    self.remaining()
                    if self.current_review() is None:
                        raise ValueError('review_source_changed')
                    self._migration_ready = self.migration_binding is not None
                    return {'ok': True, 'payload': payload, 'name': 'progetto.zip',
                        'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload),
                        'history': self.history,
                        'model_review': self.review_report,
                        'host_support': self.support,
                        'launch_observed': False, 'desktop_saved': False}
            return {'ok': False, 'reason': 'correction_limit', 'history': self.history,
                    'review_status': self.review_status, 'model_review': self.review_report}
        except asyncio.CancelledError:
            if self.review_status == 'pending':
                self.review_status = 'incomplete'
            self.cancel.set()
            raise
        except (TimeoutError, OSError, ValueError) as error:
            review_incomplete = self.review_status == 'pending'
            if review_incomplete:
                self.review_status = 'incomplete'
            reason = str(error) or ('developer_deadline' if time.monotonic() >= self.deadline
                                   else 'local_model_timeout')
            metrics = getattr(error, 'metrics', getattr(error.__cause__, 'metrics', {}))
            self.history.append({'phase': 'failure', 'ok': False, 'reason': reason, 'metrics': metrics,
                                 **({'host_context_prerequisites': copy.deepcopy(self._host_context_prerequisites)}
                                    if self._host_context_prerequisites is not None else {}),
                                 **({'plan_error': error.plan_error} if hasattr(error, 'plan_error') else {}),
                                 **({'scope': 'model_static_review'} if review_incomplete else {})})
            return {'ok': False, 'reason': reason, 'metrics': metrics, 'history': self.history,
                    'review_status': self.review_status, 'model_review': self.review_report}

        finally:
            if not self._migration_ready:
                self.close_migration()
