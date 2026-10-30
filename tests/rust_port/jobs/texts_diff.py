"""Pin the bytes the model reads: every prompt, instruction, tool table and schema of the Rust
developer job against the live Python module values (run under the shipped CPython 3.12, D6).

    EARENDEL_CORE_BRIDGE=... python3 -B tests/rust_port/jobs/texts_diff.py

Context budgets are byte-pinned (LEARNINGS), so a single byte of difference fails.
"""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'scripts'))
import bridge  # noqa: E402
import extract_texts  # noqa: E402


def main():
    import developer_jobs as jobs
    import developer_tools as tools
    rid = bridge.shared().call('obj.new', {'class': 'developer_jobs.Job', 'params': {
        'args': {'contract': {}, 'model': None, 'prepared_support': None}, '__state__': None,
        '__class__': {'tool_loop': True}}})['__rust_object__']
    rust = bridge.shared().call('obj.call', {'id': rid, 'method': 'fn.constants', 'params': {'args': {}}})
    expected = {name: getattr(jobs, name) for name in (
        'SOURCE_VERIFICATION_ACTION', 'MACOS_API_EXAMPLE', 'INSTRUCTION', 'NON_RUST_INSTRUCTION',
        'COMPACT_NON_RUST_INSTRUCTION', 'NODE_PREVIEW_SPEC', 'SQLITE_MIGRATION_SPEC', 'COMPACT_NODE_PREVIEW_SPEC',
        'COMPACT_SQLITE_MIGRATION_SPEC', 'TEST_EVIDENCE_NOTE', 'PLAN_SCHEMA', 'CONTEXT_BYTES')}
    expected['SUPPORT_API'] = extract_texts.support_api()
    expected.update({name: getattr(tools, name) for name in (
        'TOOL_INSTRUCTION', 'NO_SHELL_INSTRUCTION', 'ACCEPTANCE_NOTE', 'REAL_INPUT_REQUIRED_NOTE',
        'OUTPUT_CHANGED_NOTE', 'REAL_INPUT_NOTE', 'VARIANTS_NOTE', 'RUST_BUILD_NOTE', 'PREVIOUS_NOTE', 'TOOLS', 'NO_SHELL_TOOLS', 'ACTOR_TURN_LIMIT_S',
        'TOOL_CONTEXT_BYTES', 'ACTOR_NUM_CTX', 'MODEL_NUM_CTX', 'SUMMARY_MAX_CHARS')})
    expected['TOOL_ARGUMENTS'] = {k: [list(r), list(o)] for k, (r, o) in tools.TOOL_ARGUMENTS.items()}
    # Rust-only extensions (the Python host is frozen, AGENTS.md §8), pinned byte for byte here:
    # read_file reads attached documents by page (M1.27, 2026-10-29); check_web drives a web job's
    # page in the host's browser (M1.29 web-verify, 2026-10-29; offered only to web jobs).
    expected['TOOL_ARGUMENTS']['read_file'] = [['path'], ['page']]
    arguments = list(expected['TOOL_ARGUMENTS'].items())
    at = [name for name, _ in arguments].index('observe_app') + 1
    expected['TOOL_ARGUMENTS'] = dict(arguments[:at] + [('check_web', [[], ['steps', 'path']])] + arguments[at:])
    for table in ('TOOLS', 'NO_SHELL_TOOLS'):
        expected[table] = json.loads(json.dumps(expected[table]))
        read_file = next(t for t in expected[table] if t['function']['name'] == 'read_file')['function']
        read_file['description'] = ('Return the current content of one project file, or of a file the person attached '
                                    'in build/in/: PDF, Word, Excel, PowerPoint and notebooks come back as text, by page.')
        read_file['parameters']['properties']['page'] = {
            'type': 'string',
            'description': 'Attached documents only: the page to start from (default 1). A reply with next_page has more.'}
    # delegate (developer_subagent): off by default, its limits, kinds and texts pinned as well.
    import developer_subagent as subagent
    expected['SUBAGENT'] = {name: getattr(subagent, name) for name in (
        'KINDS', 'RULES', 'MAX_TURNS', 'MAX_CALLS_PER_TURN', 'DELEGATIONS_PER_JOB', 'TASK_CHARS', 'RESULT_CHARS',
        'CONTEXT_BYTES', 'OUTPUT_TOKENS', 'THINK_BUDGET_BYTES', 'WALL_LIMIT_S', 'ARGUMENTS', 'INSTRUCTION',
        'TOOL', 'REPORT')}
    expected['SUBAGENT']['KINDS'] = {k: list(v) for k, v in subagent.KINDS.items()}
    expected['SUBAGENT']['ARGUMENTS'] = [list(part) for part in subagent.ARGUMENTS]
    # Rust-only (2026-10-30, founder): builder subagents (kind build, developer_builder.rs) own a
    # part in their own copy; several parts of one turn run at once. Pinned byte for byte.
    expected['SUBAGENT']['KINDS']['build'] = ['list_files', 'read_file', 'read_skill', 'run_check', 'run_command',
                                             'write_file', 'apply_edit', 'delete_file']
    expected['SUBAGENT']['RULES'] = dict(expected['SUBAGENT']['RULES'], build=(
        'You build one part of the project in your own copy of it: write the code of your part, only in the files '
        'listed in <part>, run its check yourself, and report what you built. When the part\'s check passes, your '
        'files are merged into the project.'))
    expected['SUBAGENT']['ARGUMENTS'] = [['task'], ['kind', 'files', 'check']]
    expected['TOOL_ARGUMENTS']['delegate'] = [['task'], ['kind', 'files', 'check']]
    expected['SUBAGENT']['TOOL'] = json.loads(json.dumps(expected['SUBAGENT']['TOOL']))
    tool = expected['SUBAGENT']['TOOL']['function']
    tool['description'] = "Hand work to a helper with a fresh, empty context, so your own context stays small. kind build: the helper builds one part of the project (a module, a file set, a test suite) in its own copy: it may change only the files you list, the host runs the part's check, and merges the files into the project when the check passes (a part whose files changed meanwhile comes back as merge_conflict). When the request has parts that do not depend on each other, or the person asks for helpers or subagents, define each part (goal, files, check) and call delegate once per part in the same turn: those parts are built at the same time. kind explore: it reads files and reports what is where; diagnose: it may also run checks and commands to find the cause of a failure; experiment: it may also write files and run them to test an idea, and everything it changed is undone afterwards. A helper cannot finish the job or ask the person. Write the task so it stands alone: the helper knows nothing of the request or of your work. You integrate the parts and finish."
    properties = tool['parameters']['properties']
    properties['task']['description'] = 'The goal and what the answer or the part must contain, standing alone.'
    properties['kind'] = {'type': 'string', 'enum': ['explore', 'diagnose', 'experiment', 'build'], 'description': 'explore (default), diagnose, experiment or build.'}
    properties['files'] = {'type': 'array', 'items': {'type': 'string'}, 'description': 'build only: the files the part may create or change (a folder ends with /).'}
    properties['check'] = {'type': 'object', 'properties': {'profile': {'type': 'string'}, 'path': {'type': 'string'}, 'command': {'type': 'string'}}, 'description': 'build only: how the host checks the part before merging: {"profile": "python_test", "path": "tests"} (the folder with the part\'s tests), {"profile": "rust_test", "path": ""}, or {"command": "python3 main.py sample.txt"}.'}
    expected['TOOL_PROFILES'] = list(tools.TOOL_PROFILES)
    import developer_workspace
    expected['COMMAND_TOOLS'] = list(developer_workspace.COMMAND_TOOLS)
    differ = []
    for name, value in expected.items():
        mine = rust.get(name)
        same = (json.dumps(mine, ensure_ascii=False).encode() == json.dumps(value, ensure_ascii=False).encode()
                if not isinstance(value, str) else mine == value and mine.encode() == value.encode())
        if not same:
            differ.append(name)
    print(f'{len(expected)} texts compared under Python {sys.version.split()[0]}: '
          f'{len(differ)} differences' + (f' ({", ".join(differ)})' if differ else ''))
    return 1 if differ else 0


if __name__ == '__main__':
    sys.exit(main())
