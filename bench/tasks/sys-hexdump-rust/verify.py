#!/usr/bin/env python3
"""L3 for sys-hexdump-rust: the delivered CLI against the real /usr/bin/xxd on hidden inputs."""
import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v


def main():
    project, keep = v.arguments()
    work = v.workdir('sys-hexdump')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.rs',))
    binary = v.build_rust(src, work, verdict)
    rng = random.Random(4127)
    cases = {'empty': b'', 'one byte': b'\x00', 'exactly 16 bytes': bytes(range(65, 81)),
             '17 bytes': bytes(range(17)), '31 bytes of text': b'The quick brown fox jumps over.',
             'all 256 byte values': bytes(range(256)), '200 KB random': rng.randbytes(200_000)}
    for name, data in cases.items():
        truth = subprocess.run(['/usr/bin/xxd'], input=data, capture_output=True, check=True).stdout
        result = v.run([str(binary)], work, stdin=data, exec_allow=[binary], timeout=30)
        if result.timed_out or result.code != 0:
            verdict.fail(f'{name}: the program did not finish normally (exit {result.code}): {result.tail()}')
            continue
        if result.stdout != truth:
            verdict.save(f'{name.replace(" ", "-")}.got', result.stdout)
            verdict.fail(f'{name}: dump differs from xxd at ' +
                         v.first_difference(result.stdout.decode('latin-1'), truth.decode('latin-1')))
    verdict.finish(f'{len(cases)} inputs compared byte for byte with /usr/bin/xxd')


if __name__ == '__main__':
    main()
