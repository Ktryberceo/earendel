"""Start-up time and idle RSS of the Python and the Rust MCP server (median of N starts).

    EARENDEL_HOST_BIN=<earendel-host> python3 -B tests/rust_port/mcp/measure.py [--starts 20]

Start-up: from spawn to the `initialize` reply on stdout. RSS: `ps -o rss` 0.5 s after that reply,
the server idle. Python is `scripts/earendel_mcp.py` as an MCP client runs it.
"""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

from mcp_diff import PY, ROOT

INIT = (json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}}) + '\n').encode()


def once(argv, env):
    started = time.perf_counter()
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    process.stdin.write(INIT)
    process.stdin.flush()
    line = process.stdout.readline()
    elapsed = time.perf_counter() - started
    assert b'protocolVersion' in line, line
    time.sleep(0.5)
    rss = int(subprocess.run(['ps', '-o', 'rss=', '-p', str(process.pid)], capture_output=True, text=True).stdout)
    process.stdin.close()
    process.wait()
    return elapsed * 1000, rss / 1024


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--starts', type=int, default=20)
    args = parser.parse_args()
    binary = os.environ.get('EARENDEL_HOST_BIN') or str(ROOT / 'host' / 'target' / 'release' / 'earendel-host')
    env = {**os.environ, 'EARENDEL_TEST_ISOLATION': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    servers = {'python': [PY, '-B', str(ROOT / 'scripts' / 'earendel_mcp.py')], 'rust': [binary, 'mcp']}
    for name, argv in servers.items():
        runs = [once(argv, env) for _ in range(args.starts)]
        ms, rss = [r[0] for r in runs], [r[1] for r in runs]
        print(f'{name}: start-up median {statistics.median(ms):.1f} ms (min {min(ms):.1f}, max {max(ms):.1f}), '
              f'idle RSS median {statistics.median(rss):.1f} MiB over {args.starts} starts')


if __name__ == '__main__':
    main()
