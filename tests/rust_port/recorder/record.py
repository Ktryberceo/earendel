"""Record developer jobs for replay (rust-migration phase 0.4): run bench tasks on the Python host
with every model call recorded, so the Rust host can later be driven by the same model answers
without a GPU and compared action by action.

    python3 tests/rust_port/recorder/record.py --marker bench/run.py --task quick --model qwen3.6:35b-coding

Every call of `developer_tools.chat_turn` and `thinking_supported` (the job's only model entry
points; the brief, acceptance and reviewer reach the model through them) is written as one JSON
line: the exact arguments and the result, or the exception with its message and metrics. The
function objects keep their identity (default arguments captured them), so only their code is
swapped for a recording wrapper.

Each run is also a normal bench run of the committed Python host: its results line goes to
docs/rust-migration/bench/python-baseline.jsonl, the Python side of the bench parity criterion.
Recordings and evidence go to output/rust-migration/ (not versioned, large).
"""
import argparse
import gzip
import importlib.util
import json
from pathlib import Path
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
OUT = ROOT / 'output' / 'rust-migration'
BASELINE = ROOT / 'docs' / 'rust-migration' / 'bench' / 'python-baseline.jsonl'

_RECORD = {'file': None, 'n': 0}


def _jsonable(value):
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except (TypeError, ValueError):
        if isinstance(value, dict):
            return {str(k): _jsonable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [_jsonable(v) for v in value]
        return {'__repr__': repr(value)}


def _write(entry):
    entry['n'] = _RECORD['n']
    entry['t'] = time.time()
    _RECORD['n'] += 1
    handle = _RECORD['file']
    if handle is not None:
        handle.write(json.dumps(_jsonable(entry), ensure_ascii=False) + '\n')
        handle.flush()


def _swap(module, name):
    """Give `module.name` a recording body; the original runs as a copy of itself."""
    function = getattr(module, name)
    original = types.FunctionType(function.__code__, function.__globals__, f'_recorded_{name}',
                                  function.__defaults__, function.__closure__)
    original.__kwdefaults__ = function.__kwdefaults__

    async def recorder(*args, **kwargs):
        entry = {'fn': name, 'args': list(args), 'kwargs': kwargs}
        try:
            result = await original(*args, **kwargs)
        except BaseException as error:
            entry['error'] = {'type': type(error).__name__, 'message': str(error),
                              'metrics': getattr(error, 'metrics', None)}
            _write(entry)
            raise
        entry['result'] = result
        _write(entry)
        return result

    module.__dict__[f'_EARENDEL_RECORDER_{name}'] = recorder
    source = f'async def {name}(*args, **kwargs):\n    return await _EARENDEL_RECORDER_{name}(*args, **kwargs)\n'
    namespace = {}
    exec(compile(source, f'<recorder {name}>', 'exec'), function.__globals__, namespace)
    function.__code__ = namespace[name].__code__
    function.__defaults__ = None
    function.__kwdefaults__ = None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--task', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--loop', default='tool')
    # Always launch with `--marker bench/run.py`: other sessions' bench/run.py look for that text in
    # process command lines (ACTIVE_PATTERN) and must see this as a running inference job.
    parser.add_argument('--marker', default='')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('bench_run', ROOT / 'bench' / 'run.py')
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    import developer_tools
    for name in ('chat_turn', 'thinking_supported'):
        _swap(developer_tools, name)
    OUT.mkdir(parents=True, exist_ok=True)
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    original_run_task = bench.run_task

    def run_task(task, **kwargs):
        stamp = time.strftime('%Y%m%d-%H%M%S')
        path = OUT / 'recordings' / f"{task['id']}-{kwargs['model'].replace(':', '_')}-{stamp}.jsonl.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, 'wt', encoding='utf-8') as handle:
            _RECORD.update(file=handle, n=0)
            _write({'fn': '__task__', 'task': task['id'], 'model': kwargs['model'], 'loop': kwargs['loop'],
                    'request': (task['dir'] / 'request.txt').read_text(), 'git': kwargs.get('git')})
            try:
                return original_run_task(task, **{**kwargs, 'out_root': OUT / 'bench', 'results': BASELINE})
            finally:
                _RECORD['file'] = None
                print(f'recorded {path}', flush=True)

    bench.run_task = run_task
    return bench.main(['--task', args.task, '--model', args.model, '--loop', args.loop, '--offline'])


if __name__ == '__main__':
    sys.exit(main())
