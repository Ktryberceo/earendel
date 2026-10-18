import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import clips


def make_video(path, seconds):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=size=160x120:rate=10:duration={seconds}',
                    '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}', '-shortest',
                    '-c:v', 'libx264', '-c:a', 'aac', str(path)], check=True)


class PlanTests(unittest.TestCase):
    def test_last_piece_is_the_remainder(self):
        self.assertEqual([round(l, 3) for _, l in clips.plan(7.4, 3)], [3, 3, 1.4])
        self.assertEqual(len(clips.plan(6.0, 3)), 2)
        self.assertEqual(len(clips.plan(2.0, 10)), 1)


class EndToEnd(unittest.TestCase):
    def test_splits_and_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / 'in.mp4'
            make_video(video, 3.5)
            out = Path(tmp) / 'out'
            done = subprocess.run([sys.executable, str(HERE / 'clips.py'), str(video), '1.5', str(out)])
            self.assertEqual(done.returncode, 0)
            index = json.loads((out / 'index.json').read_text())
            self.assertEqual([row['file'] for row in index], ['clip_001.mp4', 'clip_002.mp4', 'clip_003.mp4'])
            self.assertEqual([row['start'] for row in index], [0.0, 1.5, 3.0])

    def test_bad_input_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run([sys.executable, str(HERE / 'clips.py'), str(Path(tmp) / 'none.mp4'), '2', str(Path(tmp) / 'o')],
                                  capture_output=True)
            self.assertEqual(done.returncode, 2)
            self.assertFalse((Path(tmp) / 'o').exists())


if __name__ == '__main__':
    unittest.main()
