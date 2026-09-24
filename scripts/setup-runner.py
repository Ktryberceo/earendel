"""Own the setup process group so closing the window also stops downloads."""
import os
import signal
import subprocess
import sys
import time


def main():
    parent = os.getppid()
    child = subprocess.Popen(["/bin/bash", *sys.argv[1:]], start_new_session=True)
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while child.poll() is None:
        if stopping or os.getppid() != parent:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            return 130
        time.sleep(0.1)
    return child.returncode


if __name__ == "__main__":
    raise SystemExit(main())
