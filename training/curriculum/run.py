"""Run training-curriculum tasks through Arc's real developer job (the bench runner, reused).

    /opt/homebrew/bin/python3 -B training/curriculum/run.py --task <id|id,id|train|heldout|all> --model <tag> [--offline]

Same job, sandbox, hidden-verifier contract and serial GPU lock as bench/run.py, with three
differences: tasks come from training/curriculum/tasks (never bench/tasks), results go to
training/curriculum/results.jsonl and evidence to <primary>/output/curriculum (never the bench's),
and a task with a `start/` folder begins from that project (a continued-project correction:
the files exist before Arc's first turn, as after an earlier delivery).
"""
import importlib.util
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASKS = HERE / 'tasks'
RESULTS = HERE / 'results.jsonl'


def bench_module():
    spec = importlib.util.spec_from_file_location('bench_run', ROOT / 'bench' / 'run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def select(selector, load):
    """`train`/`heldout` select by each task's pre-registered split; anything else is bench syntax."""
    if selector in ('train', 'heldout'):
        return [task for task in load('all') if task.get('split') == selector]
    return load(selector)


def seeded(run_job):
    """Copy the task's start/ project into the job's project before the job begins."""
    async def job(task, request, model, loop, project, evidence, log):
        start = task['dir'] / 'start'
        if start.is_dir():
            shutil.copytree(start, project, dirs_exist_ok=True)
            log(f'project seeded from start/ ({sum(1 for p in start.rglob("*") if p.is_file())} files)')
        return await run_job(task, request, model, loop, project, evidence, log)
    return job


def main(argv=None):
    run = bench_module()
    original_load, original_run_task = run.load_tasks, run.run_task
    run.load_tasks = lambda selector, tasks_dir=TASKS: select(selector, lambda s: original_load(s, tasks_dir))
    output = run.EVIDENCE_ROOT / 'output' / 'curriculum'

    def run_task(task, **kwargs):
        kwargs.setdefault('out_root', output)
        kwargs.setdefault('results', RESULTS)
        kwargs.setdefault('job_runner', seeded(run.run_job))
        return original_run_task(task, **kwargs)

    run.run_task = run_task
    return run.main(argv)


if __name__ == '__main__':
    sys.exit(main())
