#!/usr/bin/env python3
"""How a developer job used run_command: per bench run, the turns, the commands by program, the
refusals (command_not_allowed and the other reasons the host refused before running) and the
outcome. Reads run.json and history.json of bench evidence folders.

    python3 bench/tools/command_use.py output/bench/2026-10-24/*-tool*
"""
import collections
import json
import sys
from pathlib import Path

REFUSED = {'command_not_allowed', 'invalid_command', 'command_path_outside_project', 'missing_built_program'}


def summary(folder):
    folder = Path(folder)
    run = json.loads((folder / 'run.json').read_text())
    history_path = folder / 'history.json'
    history = json.loads(history_path.read_text()) if history_path.exists() else []
    commands = [row for row in history if isinstance(row, dict) and row.get('phase') == 'command']
    refused = [row for row in commands if row.get('reason') in REFUSED]
    return {'task': run['task'], 'shell': run.get('shell', True), 'outcome': run['outcome'],
            'minutes': run['minutes'], 'turns': run.get('rounds'), 'commands': len(commands),
            'refused': len(refused), 'refused_by': dict(collections.Counter(row.get('reason') for row in refused)),
            'programs': dict(collections.Counter(row.get('program') for row in commands)),
            'failed_runs': sum(1 for row in commands if not row.get('ok') and row.get('reason') not in REFUSED),
            'job': run['job']['reason'], 'evidence': str(folder)}


if __name__ == '__main__':
    for folder in sys.argv[1:]:
        if (Path(folder) / 'run.json').exists():
            print(json.dumps(summary(folder), ensure_ascii=False))
