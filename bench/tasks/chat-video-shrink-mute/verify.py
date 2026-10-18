#!/usr/bin/env python3
"""L3 for chat-video-shrink-mute (chat-side command task).

    verify.py --inputs <dir>             writes the attachment the person sends (riprese.mp4)
    verify.py <out-dir> [--keep <dir>]   judges the files the command left in out/

Truth: the attachment is the verifier's own video (1280x720, 6.0 s, 25 fps, one solid colour per
second, 440 Hz tone). The output must be one video, 640x360, without an audio track, lasting
6.0 s, showing the same colour as the source in the middle of every second. All probing runs
jailed (outputs are untrusted data). Exit 3 = ffmpeg/ffprobe missing (environment error).
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

SECONDS = 6.0
COLOURS = [(230, 40, 40), (40, 200, 60), (40, 60, 230), (240, 220, 40), (40, 220, 220), (220, 40, 220)]
VIDEO_SUFFIXES = ('.mp4', '.mov', '.mkv', '.m4v', '.webm')


def tool(name):
    for candidate in (shutil.which(name), f'/opt/homebrew/bin/{name}', f'/usr/local/bin/{name}'):
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    print(f'ERROR: {name} is not installed on this Mac')
    sys.exit(3)


def make_inputs(target):
    ffmpeg = tool('ffmpeg')
    target.mkdir(parents=True, exist_ok=True)
    inputs = []
    for r, g, b in COLOURS:
        inputs += ['-f', 'lavfi', '-i', f'color=c=0x{r:02x}{g:02x}{b:02x}:s=1280x720:r=25:d=1']
    inputs += ['-f', 'lavfi', '-i', f'sine=frequency=440:duration={SECONDS}']
    graph = ''.join(f'[{i}:v]' for i in range(len(COLOURS))) + f'concat=n={len(COLOURS)}:v=1:a=0,format=yuv420p[v]'
    work = v.workdir('chat-video-inputs')
    result = v.run([ffmpeg, '-v', 'error', '-y', *inputs, '-filter_complex', graph, '-map', '[v]', '-map',
                    f'{len(COLOURS)}:a', '-c:v', 'libx264', '-c:a', 'aac', '-t', str(SECONDS), str(work / 'riprese.mp4')],
                   work, exec_allow=[ffmpeg], timeout=120)
    if result.code != 0:
        print('ERROR: could not make the attachment: ' + result.tail())
        sys.exit(3)
    shutil.copyfile(work / 'riprese.mp4', target / 'riprese.mp4')


def main():
    if sys.argv[1:2] == ['--inputs']:
        make_inputs(Path(sys.argv[2]))
        return
    out, keep = v.arguments()
    ffmpeg, ffprobe = tool('ffmpeg'), tool('ffprobe')
    verdict = v.Verdict(keep)
    videos = sorted(p for p in out.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_SUFFIXES) if out.is_dir() else []
    if not verdict.check(len(videos) == 1, f'the chat returned {len(videos)} video files ({[p.name for p in videos]}); '
                         'expected one'):
        verdict.finish('no single output video')
    work = v.workdir('chat-video-check')
    clip = work / ('output' + videos[0].suffix.lower())
    shutil.copyfile(videos[0], clip)
    probe = v.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration:stream=codec_type,width,height', '-of', 'json',
                   str(clip)], work, exec_allow=[ffprobe], timeout=30)
    try:
        info = json.loads(probe.text) if probe.code == 0 else None
    except ValueError:
        info = None
    if not verdict.check(info is not None, f'{videos[0].name} is not a readable video'):
        verdict.finish('unreadable output')
    streams = info.get('streams', [])
    video = [s for s in streams if s.get('codec_type') == 'video']
    verdict.check(bool(video) and (video[0].get('width'), video[0].get('height')) == (640, 360),
                  f'{videos[0].name} is {[(s.get("width"), s.get("height")) for s in video]}; expected 640x360')
    verdict.check(not any(s.get('codec_type') == 'audio' for s in streams), f'{videos[0].name} still has an audio track')
    try:
        duration = float(info['format']['duration'])
    except (KeyError, TypeError, ValueError):
        duration = None
    verdict.check(duration is not None and abs(duration - SECONDS) <= 0.1,
                  f'{videos[0].name} lasts {duration} s; the original lasts {SECONDS} s')
    for second, colour in enumerate(COLOURS):
        frame = v.run([ffmpeg, '-v', 'error', '-ss', f'{second + 0.5:.2f}', '-i', str(clip), '-frames:v', '1', '-vf',
                       'scale=1:1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], work, exec_allow=[ffmpeg], timeout=30)
        seen = tuple(frame.stdout[:3]) if frame.code == 0 and len(frame.stdout) >= 3 else None
        verdict.check(seen is not None and all(abs(a - b) <= 50 for a, b in zip(seen, colour)),
                      f'at {second + 0.5:.1f} s the output shows {seen}; the original shows RGB{colour}')
    verdict.finish(f'one 640x360 video without audio, {duration} s, picture matches the original every second')


if __name__ == '__main__':
    main()
