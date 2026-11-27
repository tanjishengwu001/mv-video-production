import importlib.util
import math
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('lyric_spectrogram', SKILL / 'scripts/lyric_spectrogram.py')
spectrum = importlib.util.module_from_spec(spec)
spec.loader.exec_module(spectrum)


class SpectrogramTests(unittest.TestCase):
    def test_known_tones_land_at_the_expected_time_and_frequency(self):
        pcm = bytearray()
        for i in range(2 * spectrum.RATE):
            t = i / spectrum.RATE
            frequency = 1000 if .5 <= t < .65 else 6000 if 1.4 <= t < 1.55 else 0
            value = int(20000 * math.sin(2 * math.pi * frequency * t)) if frequency else 0
            pcm.extend(struct.pack('<h', value))
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / 'review.assets'
            assets.mkdir()
            data = spectrum.generate(pcm, assets, 'track-0')
            image = assets / 'spectrogram/track-0-000.png'
            rgb = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(image),
                                           '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'])
            def brightness(x, y):
                position = (y * 200 + x) * 3
                return sum(rgb[position:position + 3])
            self.assertGreater(brightness(57, 448), brightness(57, 128) + 100)
            self.assertGreater(brightness(145, 128), brightness(145, 448) + 100)
            self.assertGreater(brightness(57, 448), brightness(30, 448) + 100)
            points = data['flux']['points']
            self.assertGreater(max(v for t, v in points if .48 <= t <= .58), .01)
            self.assertGreater(max(v for t, v in points if 1.38 <= t <= 1.5), .01)
            self.assertEqual(data['tiles'][0]['start'], 0)
            self.assertEqual(data['tiles'][0]['end'], 2)
            self.assertEqual(data['frequency_max_hz'], 8000)


if __name__ == '__main__':
    unittest.main()
