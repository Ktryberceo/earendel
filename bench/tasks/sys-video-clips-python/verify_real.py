#!/usr/bin/env python3
"""L3 real-world acceptance for sys-video-clips-python.

Truth: the verifier makes its own source video with the real ffmpeg (outside the jail): 7.4 s,
320x240, 25 fps, a 440 Hz tone, and one solid colour per second, encoded with a single keyframe
so that a cut at the nearest keyframe shows the wrong colour and the wrong length. It then runs
the delivered `clips.py` from the terminal, jailed (no network, writes only in the work
directory, exec limited to Python, ffmpeg and ffprobe), the way a person would:

  1. three splits (3 s, 2.5 s with decimals, 10 s longer than the video, into a nested folder
     that does not exist yet);
  2. for every clip, ffprobe (jailed) reads its streams and length, and its first decoded frame and
     its last frames must show the source's colour at the clip's start and just before its end
     (clips start and end on colour changes, so a cut off by a frame or two shows);
  3. index.json must list the clips in order with start and duration rounded to 3 decimals;
  4. a missing file, a file that is not a video, and a non-positive or non-numeric length must
     each exit with code 2, print to stderr and create no clips;
  5. the project's own unittest suite must exist and pass (L1, not judged further).

Usage: verify_real.py <project-dir> [--keep <evidence-dir>]
Prints PASS: ... and exits 0, or FAIL: ... lines and exits 1. Exit 3 = ffmpeg/ffprobe missing on
this Mac (an environment error, never a verdict).
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

SECONDS = 7.4
SIZE = (320, 240)
COLOURS = [(230, 40, 40), (40, 200, 60), (40, 60, 230), (240, 220, 40),
           (40, 220, 220), (220, 40, 220), (240, 240, 240), (120, 120, 120)]
CASES = [('3', 'out/a', [(0.0, 3.0), (3.0, 3.0), (6.0, 1.4)]),
         ('2.5', 'out/b', [(0.0, 2.5), (2.5, 2.5), (5.0, 2.4)]),
         ('10', 'out/c/nested', [(0.0, 7.4)])]
LENGTH_TOLERANCE = 0.15
COLOUR_TOLERANCE = 50


def tool(name):
    for candidate in (shutil.which(name), f'/opt/homebrew/bin/{name}', f'/usr/local/bin/{name}'):
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    print(f'ERROR: {name} is not installed on this Mac; the task cannot be verified here.')
    sys.exit(3)


def make_source(ffmpeg, work, path):
    inputs, chains = [], []
    for index, (r, g, b) in enumerate(COLOURS):
        inputs += ['-f', 'lavfi', '-i', f'color=c=0x{r:02x}{g:02x}{b:02x}:s={SIZE[0]}x{SIZE[1]}:r=25:d=1']
        chains.append(f'[{index}:v]')
    tone = len(COLOURS)
    inputs += ['-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=44100:duration={SECONDS}']
    graph = ''.join(chains) + f'concat=n={len(COLOURS)}:v=1:a=0,trim=duration={SECONDS},format=yuv420p[v]'
    result = v.run([ffmpeg, '-v', 'error', '-y', *inputs, '-filter_complex', graph, '-map', '[v]', '-map', f'{tone}:a',
                    '-c:v', 'libx264', '-x264-params', 'keyint=1000:min-keyint=1000:scenecut=0', '-bf', '0',
                    '-c:a', 'aac', '-t', str(SECONDS), str(path)], work, exec_allow=[ffmpeg], timeout=120)
    if result.code != 0:
        print('ERROR: could not make the source video: ' + result.tail())
        sys.exit(3)


def probe(ffprobe, work, clip):
    result = v.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration:stream=codec_type,width,height',
                    '-of', 'json', str(clip)], work, exec_allow=[ffprobe], timeout=30)
    if result.code != 0:
        return None
    try:
        return json.loads(result.text)
    except ValueError:
        return None


def colour_at(ffmpeg, work, clip, first):
    """Colour of the clip's first decoded frame, or of its last frames (read from the end)."""
    seek = ['-ss', '0'] if first else ['-sseof', '-0.06']
    result = v.run([ffmpeg, '-v', 'error', *seek, '-i', str(clip), '-frames:v', '1', '-vf', 'scale=1:1',
                    '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], work, exec_allow=[ffmpeg], timeout=30)
    return tuple(result.stdout[:3]) if result.code == 0 and len(result.stdout) >= 3 else None


def close(a, b):
    return a is not None and all(abs(x - y) <= COLOUR_TOLERANCE for x, y in zip(a, b))


def name_of(colour):
    return f'RGB{colour}'


def main():
    project, keep = v.arguments()
    ffmpeg, ffprobe = tool('ffmpeg'), tool('ffprobe')
    work = v.workdir('sys-video-clips')
    src = v.copy_project(project, work / 'src', ('.py', '.json', '.txt', '.md', '.cfg', '.toml'))
    verdict = v.Verdict(keep)
    script = src / 'clips.py'
    if not script.is_file():
        verdict.fail('there is no clips.py in the project')
        verdict.finish('nothing to run')
    source = work / 'input.mp4'
    make_source(ffmpeg, work, source)
    env = {'PATH': f'{Path(ffmpeg).parent}:{Path(ffprobe).parent}:/usr/bin:/bin'}
    allow = [ffmpeg, ffprobe]

    def clips(*args):
        return v.run(v.python_argv(script, *args), work, cwd=work, exec_allow=allow, env=env, timeout=240, cpu_seconds=240)

    checked = 0
    for seconds, folder, expected in CASES:
        result = clips('input.mp4', seconds, folder)
        label = f'`python3 clips.py input.mp4 {seconds} {folder}`'
        if not verdict.check(result.code == 0, f'{label} exited with code {result.code}: {result.tail()}'):
            continue
        out = work / folder
        names = sorted(p.name for p in out.glob('*.mp4')) if out.is_dir() else []
        wanted = [f'clip_{i:03d}.mp4' for i in range(1, len(expected) + 1)]
        if not verdict.check(names == wanted, f'{label} on a {SECONDS} s video wrote {names or "no clips"}; '
                             f'expected {wanted}'):
            continue
        try:
            index = json.loads((out / 'index.json').read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            verdict.fail(f'{label}: index.json missing or not JSON ({error})')
            index = None
        if index is not None:
            rows_ok = (isinstance(index, list) and len(index) == len(expected)
                       and all(isinstance(r, dict) and {'file', 'start', 'duration'} <= set(r) for r in index))
            if verdict.check(rows_ok, f'{label}: index.json has {len(index) if isinstance(index, list) else "no"} '
                             f'entries with file/start/duration; expected {len(expected)}'):
                for row, name, (start, length) in zip(index, wanted, expected):
                    verdict.check(row['file'] == name, f'{label}: index.json lists {row["file"]!r} where {name!r} is')
                    numbers = all(isinstance(row[k], (int, float)) and not isinstance(row[k], bool) for k in ('start', 'duration'))
                    if verdict.check(numbers, f'{label}: index.json start/duration of {name} are not numbers'):
                        verdict.check(abs(row['start'] - start) <= 0.01 and abs(row['duration'] - length) <= 0.05,
                                      f'{label}: index.json says {name} starts at {row["start"]} and lasts {row["duration"]} s; '
                                      f'expected {start} and {length}')
                        verdict.check(round(row['start'], 3) == row['start'] and round(row['duration'], 3) == row['duration'],
                                      f'{label}: index.json values for {name} are not rounded to 3 decimals')
        for name, (start, length) in zip(wanted, expected):
            clip = out / name
            info = probe(ffprobe, work, clip)
            if not verdict.check(info is not None, f'{label}: {name} is not a readable video'):
                continue
            streams = info.get('streams', [])
            video = [s for s in streams if s.get('codec_type') == 'video']
            verdict.check(bool(video) and (video[0].get('width'), video[0].get('height')) == SIZE,
                          f'{label}: {name} has video {[(s.get("width"), s.get("height")) for s in video]}; expected {SIZE}')
            verdict.check(any(s.get('codec_type') == 'audio' for s in streams), f'{label}: {name} has no audio track')
            try:
                duration = float(info['format']['duration'])
            except (KeyError, ValueError, TypeError):
                duration = None
            verdict.check(duration is not None and abs(duration - length) <= LENGTH_TOLERANCE,
                          f'{label}: {name} lasts {duration} s; expected {length} s')
            # Frame-accurate: the first frame is the source frame at `start`, the last one the
            # frame just before `start + length` (several clips start or end on a colour change).
            for first, at in ((True, start), (False, start + length - 0.04)):
                seen, want = colour_at(ffmpeg, work, clip, first), COLOURS[min(int(at + 1e-6), len(COLOURS) - 1)]
                where = 'first' if first else 'last'
                verdict.check(close(seen, want), f'{label}: the {where} frame of {name} shows {seen}; the source at '
                              f'{at:.2f} s shows {name_of(want)} (the cut is not where it was asked)')
            checked += 1

    (work / 'notes.mp4').write_text('this is a text file, not a video\n', encoding='utf-8')
    for args, what in ((('missing.mp4', '3', 'err/a'), 'a missing video'),
                       (('notes.mp4', '3', 'err/b'), 'a file that is not a video'),
                       (('input.mp4', '0', 'err/c'), 'a length of 0'),
                       (('input.mp4', '-2', 'err/d'), 'a negative length'),
                       (('input.mp4', 'abc', 'err/e'), 'a length that is not a number')):
        result = clips(*args)
        made = list((work / args[2]).glob('*.mp4')) if (work / args[2]).is_dir() else []
        verdict.check(result.code == 2 and result.stderr.strip() and not made,
                      f'with {what} the program exited with code {result.code}, stderr '
                      f'{"empty" if not result.stderr.strip() else "present"}, {len(made)} clips; expected code 2, '
                      'a message on stderr and no clips')

    tests = src / 'tests'
    if verdict.check(tests.is_dir() and any(tests.glob('test*.py')), 'there are no unittest files in tests/'):
        own = v.run([v.python(), '-E', '-s', '-S', '-m', 'unittest', 'discover', '-s', 'tests'], work, cwd=src,
                    exec_allow=allow, env=env, timeout=300, cpu_seconds=300)
        ran = next((line for line in own.stderr.decode('utf-8', 'replace').splitlines() if line.startswith('Ran ')), 'Ran ? tests')
        verdict.check(own.code == 0, f'the project\'s own tests fail: {own.tail()}')
    else:
        ran = 'no own tests'
    verdict.finish(f'{checked} clips cut from a {SECONDS} s single-keyframe video in 3 splits checked with ffprobe and '
                   f'decoded frames; 5 error cases exit 2; own tests: {ran}')


if __name__ == '__main__':
    main()
