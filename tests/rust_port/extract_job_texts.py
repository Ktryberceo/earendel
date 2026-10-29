"""Extract the texts the model reads (instructions, schemas, the oracle runner) from the Python
job modules into host/crates/job/texts/, where the Rust ports embed them with include_str!.

    python3 -B tests/rust_port/extract_job_texts.py          # write the files
    python3 -B tests/rust_port/extract_job_texts.py --check  # exit 1 if a file differs

Text files hold the exact string; schemas are json.dumps(schema) with Python's default
separators, so their key order (sent to Ollama as `format`) is kept.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'host' / 'crates' / 'job' / 'texts'
sys.path.insert(0, str(ROOT / 'scripts'))


def texts():
    import developer_acceptance as acc
    import developer_brief as brief
    import developer_review_v2 as v2
    out = {}
    for name in ('EXTRACT_INSTRUCTION', 'TRACE_INSTRUCTION', 'MISMATCH_INSTRUCTION', 'JUDGE_INSTRUCTION'):
        out[f'review_v2_{name.lower()}.txt'] = getattr(v2, name)
    for name in ('EXTRACT_SCHEMA', 'TRACE_SCHEMA', 'MISMATCH_SCHEMA', 'JUDGE_SCHEMA'):
        out[f'review_v2_{name.lower()}.json'] = json.dumps(getattr(v2, name))
    out['brief_instruction.txt'] = brief.BRIEF_INSTRUCTION
    out['brief_schema.json'] = json.dumps(brief.BRIEF_SCHEMA)
    out['brief_check_instruction.txt'] = brief.CHECK_INSTRUCTION
    out['brief_check_schema.json'] = json.dumps(brief.CHECK_SCHEMA)
    for runtime, text in brief.ENVIRONMENT.items():
        out[f'brief_environment_{runtime}.txt'] = text
    out['acceptance_spec_instruction.txt'] = acc.SPEC_INSTRUCTION
    out['acceptance_spec_schema.json'] = json.dumps(acc.SPEC_SCHEMA)
    out['acceptance_runner.py.txt'] = acc.RUNNER
    import developer_checker as checker
    out['checker_contract_instruction.txt'] = checker.CONTRACT_INSTRUCTION
    out['checker_judge_instruction.txt'] = checker.JUDGE_INSTRUCTION
    out['checker_contract_schema.json'] = json.dumps(checker.CONTRACT_SCHEMA)
    out['checker_judge_schema.json'] = json.dumps(checker.JUDGE_SCHEMA)
    out['checker_vision_schema.json'] = json.dumps(checker.VISION_SCHEMA)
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
