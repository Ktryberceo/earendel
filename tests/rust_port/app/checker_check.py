"""The host's independent checker decides "Progetto verificato" (docs/acceptance-checks.md), on a built host.

    <app python3> -B tests/rust_port/app/checker_check.py --host <app>/Contents/Resources/earendel-host \\
        --scratch <short dir> --case good|ignores-input [--python <app python3>] [--scripts <app>/Contents/Resources]

One developer job in an isolated host (free port, HOME and TMPDIR in <scratch>, fake Open WebUI and a
fake Ollama that scripts the whole job; never 47321/47322/11434). Arc writes a Rust program that prints
the multiplication table of the number it is given; the scripted contract has two checks whose correct
outputs differ (`build/app 7` shows "7 x 10 = 70", `build/app 3` shows "3 x 10 = 30").
- `good`: the program reads its argument. Pass: the delivery's first words are "Progetto verificato".
- `ignores-input`: the program always prints the table of 7. Pass: the checker refuses the finish
  (history `phase: checker`, not observed_pass) and the delivery says "Consegnato con riserve".
No model writes the label: the fake actor's summary claims success in both cases.
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'task_loop'))
sys.path.insert(0, str(HERE))
from fakes import JobOllama, table  # noqa: E402
from example_value_check import isolated_host  # noqa: E402

SOURCES = {
    'good': 'use std::env;\nfn main() {\n    let n: i64 = env::args().nth(1).and_then(|a| a.parse().ok()).unwrap_or(0);\n'
            '    for i in 1..=10 {\n        println!("{} x {} = {}", n, i, n * i);\n    }\n}\n',
    'ignores-input': 'fn main() {\n    for i in 1..=10 {\n        println!("7 x {} = {}", i, 7 * i);\n    }\n}\n',
}


class CheckerOllama(JobOllama):
    """JobOllama with a Rust actor and a scripted acceptance contract of two differing checks."""

    def __init__(self, case):
        self.source = SOURCES[case]
        super().__init__()

    def structured(self, payload):
        keys = set((payload['format'] or {}).get('properties', {}))
        if {'goal', 'requirements'} <= keys:
            return {'goal': 'A Rust program that prints the multiplication table of the number it is given.',
                    'requirements': ['`app N` prints N x 1 to N x 10, one per line.'],
                    'interfaces': ['app N'], 'constraints': ['Standard library only.'], 'acceptance': [],
                    'open_questions': []}
        if {'kind', 'command', 'output', 'checks'} <= keys:
            check = lambda n: {'given': {'args': [str(n)], 'stdin': '', 'files': [], 'keys': ''},
                               'sees': f'the table of {n}, ten lines', 'shows': [f'{n} x 10 = {10 * n}']}
            return {'kind': 'cli', 'command': ['build/app'], 'output': '', 'checks': [check(7), check(3)]}
        if 'applicable' in keys:
            return {'applicable': False, 'command': [], 'oracle': '', 'examples': []}
        if 'traces' in keys:
            return {'traces': [{'number': 1, 'actual': 'The loop prints the ten lines.', 'status': 'met',
                                'quote': 'for i in 1..=10 {'}], 'defects': []}
        return super().structured(payload)

    def actor(self, payload):
        turn = 1 + sum(1 for m in payload['messages'] if m.get('role') == 'assistant')
        steps = [[{'function': {'name': 'write_file', 'arguments': {'path': 'main.rs', 'content': self.source}}}],
                 [{'function': {'name': 'run_check', 'arguments': {'profile': 'rust_build', 'path': 'main.rs'}}}],
                 [{'function': {'name': 'run_command', 'arguments': {'command': 'build/app 7', 'stdin': ''}}}]]
        if turn <= len(steps):
            return steps[turn - 1]
        return [{'function': {'name': 'finish', 'arguments': {'summary': 'Verified: build/app N prints the table.'}}}]


def checker_rows(home):
    rows = []
    for path in sorted((home / 'projects').glob('*/.earendel-jobs/*.json')):
        try:
            stack = [json.loads(path.read_text())]
        except ValueError:
            continue
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                if item.get('phase') == 'checker':
                    rows.append({k: item.get(k) for k in ('step', 'state', 'reason', 'ok')})
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', required=True)
    parser.add_argument('--scratch', required=True)
    parser.add_argument('--case', choices=sorted(SOURCES), required=True)
    parser.add_argument('--python', default=None)
    parser.add_argument('--scripts', default=None)
    parser.add_argument('--job-limit', type=int, default=300)
    args = parser.parse_args()
    ollama = CheckerOllama(args.case)
    text = 'costruiscimi un programma python che stampa la tabellina del 7'  # leak_check's wording: it routes
    state, final, idle, home = isolated_host(args, ollama, text, 'c-checker')
    rows = checker_rows(home)
    # The delivery starts with the folded steps (rust/progress-inline); the host's headline follows them.
    verified, reserved = 'Progetto verificato' in final, 'Consegnato con riserve' in final
    print(f'state={state or "-"} idle={idle} ollama_chats={ollama.chats}')
    for row in rows:
        print('checker ' + json.dumps(row, ensure_ascii=False))
    if args.case == 'good':
        passed = idle and state == 'verified_build' and verified and not reserved
    else:
        refused = any(row.get('state') != 'observed_pass' for row in rows)
        passed = idle and state == 'verified_build' and refused and reserved and not verified
    label = 'Progetto verificato' if verified else 'Consegnato con riserve' if reserved else 'no headline'
    print(('PASS' if passed else 'FAIL') + f'  {args.case}: the host wrote "{label}"')
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
