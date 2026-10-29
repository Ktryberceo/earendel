"""The differential's fake developer job (no model, no network): `python3 -B fake_job.py`.

Reads `{"request", "language", "project", "model"}` on stdin; the request's first word picks the
behaviour. `hold:<token>` waits for `$FAKE_JOB_CONTROL/release-<token>` after writing
`ready-<token>`, so a driver can keep a build running deterministically.
"""
import json
import os
from pathlib import Path
import signal
import sys
import time


def emit(**event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def notify(text):
    emit(event='notify', text=text)


def write(project, relative, text='x\n'):
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def main():
    spec = json.loads(sys.stdin.read())
    project, word = Path(spec['project']), spec['request'].split()[0] if spec['request'].split() else ''
    control = Path(os.environ.get('FAKE_JOB_CONTROL', '.'))
    notify(f'brief written ({spec["language"]}, model {spec["model"]})')
    write(project, 'main.py', 'print(1)\n')
    if word.startswith('hold:'):
        token = word.split(':', 1)[1]
        (control / f'ready-{token}').write_text('')
        for _ in range(3000):
            if (control / f'release-{token}').exists():
                break
            time.sleep(0.01)
        emit(event='result', result={'ok': True})
    elif word == 'ok':
        for relative in ('src/lib.py', 'src/deep/x/y.txt', 'README.md', '.hidden', '.git/config', 'build/out.bin',
                         'target/debug/app', 'src/build/inner.txt', 'src/.cache/z', 'Zeta.txt', 'alpha.txt',
                         'città.txt', 'src/target', 'buildx/ok.txt'):
            write(project, relative)
        os.symlink('main.py', project / 'link-to-file.py')
        os.symlink('src', project / 'link-to-dir')
        os.symlink('missing', project / 'broken-link')
        (project / 'empty-dir').mkdir()
        notify('tests passed')
        emit(event='result', result={'ok': True, 'reason': 'ignored when ok'})
    elif word == 'many':
        for index in range(60):
            write(project, f'f{index:03d}.txt')
        emit(event='result', result={'ok': True})
    elif word == 'chatty':
        for index in range(25):
            notify(f'step {index} ' + ('é😀' if index % 2 else 'x' * (350 if index == 20 else 3)))
        notify(5)
        notify(None)
        notify(['a', {'b': 1.5}])
        emit(event='result', result={'ok': False, 'reason': 'review_rejected'})
    elif word == 'fail':
        emit(event='result', result={'ok': False, 'reason': 'turn_limit'})
    elif word == 'noreason':
        emit(event='result', result={'ok': False})
    elif word == 'emptyreason':
        emit(event='result', result={'ok': 0, 'reason': ''})
    elif word == 'numreason':
        emit(event='result', result={'ok': False, 'reason': 7})
    elif word == 'listreason':
        emit(event='result', result={'ok': [], 'reason': ['a', 1]})
    elif word == 'truthy':
        emit(event='result', result={'ok': 'yes'})
    elif word == 'nondict':
        emit(event='result', result=[1, 2])
    elif word == 'nullresult':
        emit(event='result', result=None)
    elif word == 'crash':
        emit(event='exception', type='RuntimeError', message='engine down')
    elif word == 'longcrash':
        emit(event='exception', type='OSError', message='ü' * 400)
    elif word == 'emptycrash':
        emit(event='exception', type='KeyError', message='')
    elif word == 'die':
        sys.exit(3)
    elif word == 'kill':
        os.kill(os.getpid(), signal.SIGKILL)
    else:
        emit(event='result', result={'ok': True})


if __name__ == '__main__':
    main()
