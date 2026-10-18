# Defect: the last, shorter piece is dropped (floor instead of ceil).
"""Split a video into fixed-length clips with ffmpeg; frame-accurate cuts (re-encode)."""
import json
import math
import subprocess
import sys
from pathlib import Path


def fail(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def probe_duration(video):
    try:
        done = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                               'format=duration:stream=codec_type', '-of', 'json', str(video)],
                              capture_output=True, text=True)
    except OSError as error:
        fail(f'ffprobe non disponibile: {error}')
    if done.returncode != 0:
        fail(f'non è un video valido: {video}')
    info = json.loads(done.stdout or '{}')
    if not info.get('streams'):
        fail(f'nessuna traccia video: {video}')
    try:
        duration = float(info['format']['duration'])
    except (KeyError, ValueError):
        fail(f'durata sconosciuta: {video}')
    if duration <= 0:
        fail(f'video vuoto: {video}')
    return duration


def plan(duration, seconds):
    count = max(1, int(duration // seconds))
    pieces = []
    for index in range(count):
        start = index * seconds
        length = min(seconds, duration - start)
        if length > 1e-3:
            pieces.append((start, length))
    return pieces


def cut(video, start, length, target):
    done = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{start:.3f}', '-i', str(video),
                           '-t', f'{length:.3f}', '-map', '0:v:0', '-map', '0:a?',
                           '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                           '-c:a', 'aac', str(target)], capture_output=True, text=True)
    if done.returncode != 0:
        fail(f'ffmpeg non è riuscito a creare {target.name}: {done.stderr.strip()[-300:]}')


def main(argv):
    if len(argv) != 3:
        fail('uso: python3 clips.py <video> <secondi> <cartella>')
    video, seconds_text, folder = Path(argv[0]), argv[1], Path(argv[2])
    try:
        seconds = float(seconds_text)
    except ValueError:
        fail(f'secondi non validi: {seconds_text}')
    if not math.isfinite(seconds) or seconds <= 0:
        fail(f'secondi non validi: {seconds_text}')
    if not video.is_file():
        fail(f'video non trovato: {video}')
    duration = probe_duration(video)
    folder.mkdir(parents=True, exist_ok=True)
    index = []
    for number, (start, length) in enumerate(plan(duration, seconds), 1):
        name = f'clip_{number:03d}.mp4'
        cut(video, start, length, folder / name)
        index.append({'file': name, 'start': round(start, 3), 'duration': round(length, 3)})
    (folder / 'index.json').write_text(json.dumps(index, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1:])
