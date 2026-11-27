import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/split-lyric-audio.py'
SKILL = SCRIPT.parents[1]


class SplitVerifiedLyricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.master = self.base / 'master.wav'
        self.raw = b''.join(struct.pack('<h', i % 20000) for i in range(2000))
        with wave.open(str(self.master), 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(1000)
            audio.writeframes(self.raw)
        self.timeline = self.base / 'timeline.json'
        self.data = {'schema': 'mv-lyric-timing-v1', 'audio': [
            {'sha256': hashlib.sha256(self.master.read_bytes()).hexdigest()}], 'phrases': [
            {'index': 1, 'lyric': '青梅', 'start': .4, 'end': 1.0, 'words': [
                {'text': '青', 'start': .5005, 'end': .675, 'state': 'verified'},
                {'text': '梅', 'start': .701, 'end': .9003, 'state': 'verified'}]},
            {'index': 2, 'lyric': '笑', 'start': 1.0, 'end': 1.4, 'words': [
                {'text': '笑', 'start': 1.05, 'end': 1.3, 'state': 'verified'}]}]}
        self.save_timeline()

    def save_timeline(self):
        self.timeline.write_text(json.dumps(self.data, ensure_ascii=False), encoding='utf-8')

    def run_split(self, directory, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), '--audio', str(self.master),
                               '--timeline', str(self.timeline), '--output-dir', str(directory),
                               *extra], capture_output=True, text=True)

    def test_exact_pcm_and_relative_timestamps_with_neighbor_warning(self):
        out = self.base / 'clips'
        result = self.run_split(out, '--phrase', '1')
        self.assertEqual(result.returncode, 0, result.stderr)
        with wave.open(str(out / '01.wav'), 'rb') as clip:
            self.assertEqual(clip.getframerate(), 1000)
            self.assertEqual(clip.getnframes(), 881)
            self.assertEqual(clip.readframes(clip.getnframes()), self.raw[300 * 2:1181 * 2])
        manifest = json.loads((out / '时间映射.json').read_text())
        segment = manifest['clips'][0]
        self.assertEqual((segment['master_start_sample'], segment['master_end_sample_exclusive']), (300, 1181))
        self.assertAlmostEqual(segment['words'][0]['clip_start_seconds'], .2005)
        self.assertTrue(segment['warnings'])
        self.assertNotEqual(self.run_split(out, '--phrase', '1').returncode, 0)

    def test_refuses_unverified_words_before_creating_output(self):
        self.data['phrases'][0]['words'][1]['state'] = 'auto'
        self.save_timeline()
        out = self.base / 'unverified'
        result = self.run_split(out, '--phrase', '1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('not been marked verified', result.stderr)
        self.assertFalse(out.exists())

    def test_refuses_a_different_master_before_creating_output(self):
        self.data['audio'][0]['sha256'] = '0' * 64
        self.save_timeline()
        out = self.base / 'wrong-master'
        result = self.run_split(out, '--phrase', '1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SHA-256 mismatch', result.stderr)
        self.assertFalse(out.exists())

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg and ffprobe required')
    def test_suno_candidates_can_flow_through_review_to_pcm_cut(self):
        plan = self.base / 'plan.json'
        plan.write_text(json.dumps({'clips': [{'index': 1, 'lyric': '青梅', 'start': .4, 'end': 1.0}]}), encoding='utf-8')
        suno = self.base / 'suno.json'
        suno.write_text(json.dumps({'status': 'complete', 'words': [
            {'word': '青', 'start_s': .5005, 'end_s': .675, 'success': True},
            {'word': '梅', 'start_s': .701, 'end_s': .9003, 'success': True}]}), encoding='utf-8')
        candidates = self.base / 'suno-candidates.json'
        subprocess.run([sys.executable, str(SKILL / 'scripts/convert-suno-alignment.py'), '--input', str(suno),
                        '--plan', str(plan), '--output', str(candidates)], check=True, capture_output=True)
        page = self.base / 'review.html'
        subprocess.run([sys.executable, str(SKILL / 'scripts/build-lyric-review.py'), '--audio', str(self.master),
                        '--plan', str(plan), '--primary', str(candidates), '--output', str(page)],
                       check=True, capture_output=True)
        payload = re.search(r'<script id="project" type="application/json">(.*?)</script>', page.read_text(), re.S)
        data = json.loads(payload.group(1))
        data['schema'] = 'mv-lyric-timing-v1'
        for word in data['phrases'][0]['words']:
            word['state'] = 'verified'
        self.timeline.write_text(json.dumps(data), encoding='utf-8')
        out = self.base / 'from-suno'
        result = self.run_split(out)
        self.assertEqual(result.returncode, 0, result.stderr)
        with wave.open(str(out / '01.wav'), 'rb') as clip:
            self.assertEqual(clip.readframes(clip.getnframes()), self.raw[300 * 2:1181 * 2])


if __name__ == '__main__':
    unittest.main()
