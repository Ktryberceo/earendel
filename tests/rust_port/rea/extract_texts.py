"""Write host/crates/job/src/rea_job/texts.json: the prompt and notice texts of scripts/rea_job.py.

The Rust job embeds that file with include_str!, so its prompt bytes are Python's by construction;
`cargo test -p earendel-job rea_job` pins their SHA-256 and the differential compares every
request. Rerun after a change of rea_job.py's texts:

    python3 -B tests/rust_port/rea/extract_texts.py [--check]
"""
import argparse
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'host/crates/job/src/rea_job/texts.json'
sys.path.insert(0, str(ROOT / 'scripts'))
CTX = '\x00CONTEXT\x00'


def constants(source):
    """Every str constant of the module (implicit concatenations already joined by ast)."""
    return [node.value for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def one(values, prefix):
    found = [v for v in values if v.startswith(prefix)]
    if len(found) != 1:
        raise SystemExit(f'{prefix!r}: {len(found)} constants')
    return found[0]


def texts():
    import rea_job
    import rea_contract
    values = constants((ROOT / 'scripts/rea_job.py').read_text(encoding='utf-8'))
    names = rea_contract.REVIEW_FIELDS
    user = {}
    for name in names:
        prefix, suffix = rea_job.explanation_review_user_content(name, CTX).split(CTX)
        user[name] = {'prefix': prefix, 'suffix': suffix}
    aggregate_prefix, aggregate_suffix = rea_job.aggregate_explanation_user_content(CTX).split(CTX)
    phases = {v: v for v in values if v.startswith('Analisi statica: ') and '{' not in v}
    return {
        'errors': rea_job.ERRORS,
        'error_default': rea_job.error_text('\x00unknown'),
        'criteria': rea_job.EXPLANATION_REVIEW_CRITERIA,
        'review_instructions': {name: rea_job.explanation_review_instructions(name) for name in names},
        'review_user': user,
        'aggregate_instructions': rea_job.aggregate_explanation_instructions(),
        'aggregate_user': {'prefix': aggregate_prefix, 'suffix': aggregate_suffix},
        'question_reference_heading': rea_job.QUESTION_REFERENCE_HEADING,
        'review_focus_heading': rea_job.REVIEW_FOCUS_HEADING,
        'model_review_focus_policy': rea_job.MODEL_REVIEW_FOCUS_POLICY,
        'model_explanation_response_shape': rea_job.MODEL_EXPLANATION_RESPONSE_SHAPE,
        'selection_instruction': one(values, 'Seleziona il seed delle prove'),
        'not_found_claim': one(values, 'Nessun seed della caratteristica'),
        'not_found_limitation': one(values, 'feature_not_found; '),
        'completed': one(values, 'Analisi statica completata'),
        'phases': phases,
        'system_head': one(values, '### Istruzioni della fase'),
        'system_common': one(values, '\n\n### Contesto comune'),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    payload = json.dumps(texts(), ensure_ascii=False, indent=1) + '\n'
    if args.check:
        same = OUT.read_text(encoding='utf-8') == payload
        print('texts.json', 'up to date' if same else 'STALE')
        return 0 if same else 1
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(payload, encoding='utf-8')
    print('wrote', OUT.relative_to(ROOT), len(payload.encode()), 'bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
