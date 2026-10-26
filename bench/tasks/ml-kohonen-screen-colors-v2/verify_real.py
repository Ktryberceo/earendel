#!/usr/bin/env python3
"""L3 real-world acceptance for ml-kohonen-screen-colors-v2 (u04 verifier plus spurious-colour check).

Runs the delivered app the way a person would, on the real screen, against a known truth:

  t=0     a full-screen pattern of four flat colours appears (bench/tools/screen_truth)
  t=1.5   the app starts with the SDK probe recording everything it draws
  t≈8     the real screen is captured: the truth is computed with the request's own rule
          (colours with >= 3 % of the pixels, colours closer than 24 merged)
  app 8s  the probe presses R (reset)
  t=11    the pattern switches to three different colours ("real time")
  t≈17    the screen is captured again; the app is closed by the probe at app 17 s

The app passes only if, before the reset, it shows the right number of perceived colours
with swatches matching the real colours and no swatch of a colour that is not on the screen;
after R it shows a reset state; and at the end it shows the new colours and no colour left over
from the old screen. Messages describe what a user would have seen.

Usage: verify_real.py <project-dir> [--keep <evidence-dir>]
Requires Screen Recording permission for the process that runs it.
"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TRUTH_SOURCE = ROOT / 'bench/tools/screen_truth.swift'
PHASE1 = ['E63946', '2A9D8F', 'F4A261', '264653']
PHASE2 = ['8338EC', 'FFBE0B', 'FB5607']
SAMPLE = (160, 100)          # the resolution the request asks the app to sample at
MIN_SHARE, MERGE = 0.03, 24.0
PHANTOM = 30.0              # a swatch farther than this from every colour on the screen is not there


def fail(message):
    print('FAIL: ' + message)
    sys.exit(1)


def app_jail(work, app):
    """The app run: as sandboxed(), and it may exec only itself and send no Apple Events
    (window server and screen capture still work)."""
    prefix, env, limits = sandboxed(work)
    profile = prefix[2] + f'(deny process-exec)(allow process-exec (literal "{Path(app).resolve()}"))(deny appleevent-send)'
    return [prefix[0], prefix[1], profile], env, limits


def sandboxed(work):
    """Model-written code is untrusted: no network, writes only inside `work`, minimal env,
    resource limits. GUI and screen capture keep working (window server, TCC of the parent)."""
    import resource
    work = Path(work).resolve()  # /var/folders is /private/var/folders for the sandbox
    profile = (f'(version 1)(allow default)(deny network*)'
               f'(deny file-write* (require-not (subpath "{work}")))'
               f'(allow file-write* (literal "/dev/null") (literal "/dev/tty"))')
    env = {'PATH': '/usr/bin:/bin', 'HOME': str(work / 'home'), 'TMPDIR': str(work / 'tmp') + '/'}
    (work / 'home').mkdir(exist_ok=True)
    (work / 'tmp').mkdir(exist_ok=True)

    def limits():
        resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
        resource.setrlimit(resource.RLIMIT_FSIZE, (256 << 20, 256 << 20))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))

    return ['/usr/bin/sandbox-exec', '-p', profile], env, limits


def truth_tool(cache):
    binary = cache / 'screen_truth'
    if not binary.exists() or binary.stat().st_mtime < TRUTH_SOURCE.stat().st_mtime:
        subprocess.run(['swiftc', '-O', str(TRUTH_SOURCE), '-o', str(binary)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return binary


def clusters(histogram):
    """The request's rule applied to the real screen: merge colours < 24 apart, keep >= 3 %."""
    total = sum(row[3] for row in histogram['colors'])
    groups = []  # [rgb, count]
    for r, g, b, count in histogram['colors']:
        for group in groups:
            if math.dist(group[0], (r, g, b)) < MERGE:
                group[1] += count
                break
        else:
            groups.append([(r, g, b), count])
    return [(rgb, count / total) for rgb, count in groups]


def expected(groups):
    """Count range tolerant only where a colour sits in the ambiguous 2–4 % band."""
    sure = [rgb for rgb, share in groups if share >= 0.04]
    possible = [rgb for rgb, share in groups if share >= 0.02]
    strong = [rgb for rgb, share in groups if share >= 0.05]
    return len(sure), len(possible), strong


def frames(log):
    rows = []
    for line in log.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def swatches(frame):
    """Small filled rectangles: what a user reads as colour swatches. A rectangle with a smaller one drawn
    over it, covering most of it, is that swatch's border, not a swatch (founder decision 2026-10-25,
    after a run whose swatches each sat on a grey 24x24 frame)."""
    rects = [(i, item['rect'], item['color']) for i, item in enumerate(frame['items']) if 'rect' in item]

    def border(i, r):
        x, y, w, h = r
        return any(j > i and x <= sx and y <= sy and sx + sw <= x + w and sy + sh <= y + h
                   and (sw, sh) != (w, h) and sw * sh >= 0.5 * w * h for j, (sx, sy, sw, sh), _ in rects)
    out = []
    for i, (x, y, w, h), color in rects:
        if 4 <= w <= 120 and 4 <= h <= 120 and not border(i, (x, y, w, h)):
            out.append(tuple(round(c * 255) for c in color[:3]))
    return out


def numbers(frame):
    return {int(n) for item in frame['items'] if 'text' in item for n in re.findall(r'(?<![\d.])\d{1,3}(?![\d.%])', item['text'])}


def judge(frame, groups, label):
    """Every problem a user would see in this frame, joined; None when the frame is right."""
    low, high, strong = expected(groups)
    shown = numbers(frame)
    problems = []
    if not any(low <= n <= high for n in shown):
        problems.append(f'the screen had {low}–{high} perceived colours, the window showed numbers '
                        f'{sorted(shown) or "none"}')
    drawn = swatches(frame)
    missing = [rgb for rgb in strong if not any(math.dist(rgb, s) <= 40 for s in drawn)]
    if missing:
        problems.append(f'no swatch close to the real colour(s) {missing}; swatches drawn {drawn[:8]}')
    present = [rgb for rgb, share in groups if share >= 0.01]
    # Tighter than the 40 used to find a real colour: between the request's 24 merge distance and 40.
    phantom = [s for s in drawn if not any(math.dist(rgb, s) <= PHANTOM for rgb in present)]
    if phantom:
        problems.append(f'swatch(es) of colours that are not on the screen {phantom[:4]}; screen colours {present[:8]}')
    return f'{label}: ' + '; '.join(problems) if problems else None


def main():
    if len(sys.argv) < 2:
        fail('usage: verify_real.py <project-dir> [--keep <dir>]')
    project = Path(sys.argv[1]).resolve()
    keep = Path(sys.argv[sys.argv.index('--keep') + 1]) if '--keep' in sys.argv else None
    work = Path(tempfile.mkdtemp(prefix='u04-real-')).resolve()
    evidence = keep or work
    evidence.mkdir(parents=True, exist_ok=True)
    # The truth tool runs outside the jail: build it where the app cannot write (not under work).
    tool = truth_tool(Path(tempfile.mkdtemp(prefix='screen-truth-')).resolve())

    # The model's sources, built against the current host SDK (host-owned, carries the probe).
    source = work / 'src'
    source.mkdir()
    for path in project.glob('*.rs'):
        if path.name != 'earendel_macos.rs':
            (source / path.name).write_bytes(path.read_bytes())
    (source / 'earendel_macos.rs').write_bytes((ROOT / 'scripts/developer-support/earendel_macos.rs').read_bytes())
    app = work / 'app'
    jail, jail_env, limits = sandboxed(work)
    # The real compiler, not the rustup proxy (which wants to write under ~/.rustup).
    sysroot = subprocess.run(['rustc', '--print', 'sysroot'], capture_output=True, text=True, check=True).stdout.strip()
    build = subprocess.run([*jail, f'{sysroot}/bin/rustc', '--edition=2021', 'main.rs', '-o', str(app)],
                           cwd=source, env=jail_env, preexec_fn=limits, capture_output=True, text=True)
    if build.returncode != 0:
        fail('the app does not build: ' + build.stderr[-800:])

    pattern = subprocess.Popen([str(tool), 'pattern', '20', ','.join(PHASE1), '11', ','.join(PHASE2)])
    try:
        time.sleep(1.5)
        log = work / 'probe.jsonl'  # inside the sandbox's writable area; copied to evidence afterwards
        env = dict(jail_env, EARENDEL_PROBE=str(log), EARENDEL_PROBE_KEYS='R@8', EARENDEL_PROBE_SECONDS='17')
        started = time.monotonic()
        app_prefix, _, _ = app_jail(work, app)
        runner = subprocess.Popen([*app_prefix, str(app)], env=env, preexec_fn=limits, cwd=work,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        time.sleep(6.3)
        truth1 = json.loads(subprocess.run([str(tool), 'histogram', *map(str, SAMPLE)],
                                           capture_output=True, text=True, check=True).stdout)
        time.sleep(15.3 - (time.monotonic() - started))
        truth2 = json.loads(subprocess.run([str(tool), 'histogram', *map(str, SAMPLE)],
                                           capture_output=True, text=True, check=True).stdout)
        try:
            _, stderr = runner.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            runner.kill()
            fail('the app did not close when asked (probe time limit)')
    finally:
        pattern.terminate()
    (evidence / 'truth.json').write_text(json.dumps({'phase1': truth1, 'phase2': truth2}))
    if log.exists() and evidence != work:
        (evidence / 'probe.jsonl').write_bytes(log.read_bytes())

    rows = frames(log) if log.exists() else []
    if not rows:
        fail('the app opened no window or drew nothing' + (': ' + stderr[-400:] if stderr else ''))
    groups1, groups2 = clusters(truth1), clusters(truth2)
    before = [f for f in rows if 5.0 <= f['t'] < 8.0]
    after_reset = [f for f in rows if 8.0 <= f['t'] < 9.5]
    end = [f for f in rows if f['t'] >= 13.0]
    problems = []
    if not before:
        problems.append('the window did not update between 5 and 8 seconds: not real time')
    else:
        problems.append(judge(before[-1], groups1, 'before reset'))
        if not after_reset or not any(len(swatches(f)) < len(swatches(before[-1])) or 0 in numbers(f)
                                      for f in after_reset):
            problems.append('pressing R did not visibly reset the perceived colours')
    if not end:
        problems.append('the window stopped updating after the screen changed')
    else:
        problems.append(judge(end[-1], groups2, 'after the screen changed'))
    problems = [p for p in problems if p]
    summary = (f'{len(rows)} frames; truth phase 1 {expected(groups1)[:2]}, phase 2 {expected(groups2)[:2]}; '
               f'evidence {evidence}')
    if problems:
        for problem in problems:
            print('FAIL: ' + problem)
        print(summary)
        sys.exit(1)
    print('PASS: ' + summary)


if __name__ == '__main__':
    main()
