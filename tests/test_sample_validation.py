"""Corrupt one video packet without changing MP4 extents or its duration."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from services.output_validation import validate_output, OutputValidationError, sample_windows


class SampleValidationTests(unittest.TestCase):
    def test_short_sample_is_not_repeated(self):
        self.assertEqual(sample_windows(3), [(0, 3)])

    def test_packet_damage(self):
        tools = Path(os.environ['APPDATA']) / 'YoutubePro/bin'
        if not (tools / 'ffmpeg.exe').exists():
            self.skipTest('Synthetic media requires FFmpeg')
        with tempfile.TemporaryDirectory(dir='build') as directory:
            path = Path(directory).resolve() / 'sample.mp4'
            subprocess.run([tools / 'ffmpeg.exe', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=s=320x180:r=10', '-t', '12', '-c:v', 'libx264',
                            '-preset', 'ultrafast', '-g', '10', path], check=True, timeout=20)
            original = path.read_bytes()
            packets = json.loads(subprocess.check_output([
                tools / 'ffprobe.exe', '-v', 'error', '-show_entries', 'packet=pos,size',
                '-of', 'json', path], timeout=10))['packets']
            start = time.monotonic()
            self.assertTrue(validate_output(path, tools, True, 12)['video'])
            print('Healthy sample', len(original), 'bytes', round(time.monotonic()-start, 3), 'seconds')
            for index in (0, 60, 110):
                with self.subTest(packet=index):
                    data = bytearray(original)
                    offset = int(packets[index]['pos'])
                    data[offset:offset+4] = b'\xff' * 4
                    path.write_bytes(data)
                    with self.assertRaises(OutputValidationError):
                        validate_output(path, tools, True, 12)
                    self.assertEqual(path.read_bytes(), data)
