"""Stands in for earendel-job-runner in the aider polyglot dry run (no model, no GPU).

Reads the spec on stdin like the real runner, records it, and edits the project: a wrong answer on
the first request, the right one once the request carries test failures. It also writes a test file
of its own, which the adapter must not copy back for grading. Output: the runner's JSON lines.
"""
import json
import os
from pathlib import Path
import sys

spec = json.loads(sys.stdin.read())
project = Path(spec['project'])
log = Path(os.environ['FAKE_RUNNER_LOG'])
with log.open('a') as fh:
    fh.write(json.dumps({'spec': spec, 'files': sorted(p.relative_to(project).as_posix()
                                                         for p in project.rglob('*') if p.is_file())}) + '\n')
print(json.dumps({'event': 'started'}), flush=True)
print(json.dumps({'event': 'notify', 'text': 'brief scritto'}), flush=True)
fixed = 'See the testing errors' in spec['request']
(project / 'greet.py').write_text("def greet(name):\n    return 'Hello, ' + name + ('!' if %s else '')\n" % fixed)
(project / '.earendel' / 'journal').mkdir(parents=True, exist_ok=True)
(project / '.earendel' / 'journal' / 'job-1.jsonl').write_text('{"event": "turn"}\n')
(project / 'test_mine.py').write_text('def test_mine():\n    assert True\n')
result = {'ok': True, 'reason': None, 'payload': {'\x00py': 'bytes', 'hex': '00ff'}}
transcript = [{'role': 'user', 'content': spec['request']}, {'role': 'assistant', 'content': 'done'}]
print(json.dumps({'event': 'result', 'result': result, 'transcript': transcript}), flush=True)
