"""Run a command with a time limit; past it, end the command and everything it started.
Usage: run_limited.py <seconds> <command> [args...]. Exits with the command's status, or 124
after printing 'timed out after N s' (a hung differential once held check.sh for two days)."""
import os
import signal
import subprocess
import sys

limit, command = float(sys.argv[1]), sys.argv[2:]
process = subprocess.Popen(command, start_new_session=True)
try:
    sys.exit(process.wait(timeout=limit))
except subprocess.TimeoutExpired:
    os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    print(f'timed out after {sys.argv[1]} s', flush=True)
    sys.exit(124)
