"""Extract the texts the model reads from developer_jobs / developer_tools / developer_subagent into
host/crates/job/src/jobs_texts/, where the Rust ports embed them with include_str!.

    python3 -B tests/rust_port/jobs/extract_texts.py          # write the files
    python3 -B tests/rust_port/jobs/extract_texts.py --check  # exit 1 if a file differs

Strings are written as they are; schemas and tool tables as json.dumps(value) with Python's
default separators (key order is what Ollama receives). The host-support API text is a literal
inside DeveloperJob.prepare_support, read with ast. The bytes are pinned again at run time by
tests/rust_port/jobs/texts_diff.py, which compares the Rust constants with the live Python ones.
"""
import argparse
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'host' / 'crates' / 'job' / 'src' / 'jobs_texts'
sys.path.insert(0, str(ROOT / 'scripts'))


def support_api():
    tree = ast.parse((ROOT / 'scripts' / 'developer_jobs.py').read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == 'api' and isinstance(value, ast.Constant):
                    return value.value
    raise SystemExit('prepare_support api literal not found')


def texts():
    import developer_jobs as jobs
    import developer_tools as tools
    out = {}
    for name in ('SOURCE_VERIFICATION_ACTION', 'MACOS_API_EXAMPLE', 'INSTRUCTION', 'NON_RUST_INSTRUCTION',
                 'COMPACT_NON_RUST_INSTRUCTION', 'NODE_PREVIEW_SPEC', 'SQLITE_MIGRATION_SPEC',
                 'COMPACT_NODE_PREVIEW_SPEC', 'COMPACT_SQLITE_MIGRATION_SPEC', 'TEST_EVIDENCE_NOTE'):
        out[f'jobs_{name.lower()}.txt'] = getattr(jobs, name)
    out['jobs_plan_schema.json'] = json.dumps(jobs.PLAN_SCHEMA)
    out['jobs_support_api.txt'] = support_api()
    for name in ('TOOL_INSTRUCTION', 'NO_SHELL_INSTRUCTION', 'ACCEPTANCE_NOTE', 'REAL_INPUT_REQUIRED_NOTE',
                 'OUTPUT_CHANGED_NOTE', 'REAL_INPUT_NOTE', 'VARIANTS_NOTE', 'RUST_BUILD_NOTE', 'PREVIOUS_NOTE'):
        out[f'tools_{name.lower()}.txt'] = getattr(tools, name)
    out['tools_tools.json'] = json.dumps(tools.TOOLS)
    out['tools_no_shell_tools.json'] = json.dumps(tools.NO_SHELL_TOOLS)
    import developer_subagent as subagent
    out['subagent_instruction.txt'] = subagent.INSTRUCTION
    out['subagent_tool.json'] = json.dumps(subagent.TOOL)
    out['subagent_report.json'] = json.dumps(subagent.REPORT)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    differ = []
    for name, text in texts().items():
        path = OUT / name
        data = text.encode('utf-8')
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                differ.append(name)
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    if differ:
        print('differ:', ', '.join(differ))
        return 1
    print('ok' if args.check else f'wrote {len(texts())} files to {OUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
