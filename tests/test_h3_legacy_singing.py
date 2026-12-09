import base64
import hashlib
import importlib.util
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path


SPEC = importlib.util.spec_from_file_location(
    'h3_performance', Path(__file__).resolve().parents[1] / 'scripts/prepare-h3-performance.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class SingingPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.master = self.root / 'master.wav'
        self.pcm = b''.join(struct.pack('<hh', i % 16384, -(i % 16384)) for i in range(48000))
        with wave.open(str(self.master), 'wb') as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(8000)
            output.writeframes(self.pcm)
        image = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jcXQAAAAASUVORK5CYII=')
        (self.root / 'ref.png').write_bytes(image)
        self.plan = {
            'schema': 'mv-h3-singing-plan-v1', 'id': 'test',
            'master_sha256': MODULE.file_hash(self.master), 'master_start': 1.12505, 'master_end': 4.5,
            'lyrics': '知否？', 'occurrence': '测试段', 'singer': '画中主唱', 'scene': '窗边',
            'camera': 'Dolly In，结束保持胸肩景别', 'lighting_environment': '窗光与轻风',
            'ending': '持续声线结束后自然放松',
            'words': [
                {'text': '知', 'start': 1.5, 'end': 1.8, 'state': 'candidate', 'basis': '测试候选'},
                {'text': '否', 'start': 2.1, 'end': 2.3, 'state': 'candidate', 'basis': '自动字尾偏短'}],
            'performance': [self.event('singing', 1.5, 2.1), self.event('sustain', 2.1, 4.3),
                            self.event('release', 4.3, 4.5)],
            'references': [{'path': 'ref.png', 'role': '身份与场景'}],
            'request_parameters': {'model': 'video/MiniMax-H3-REF2VA-MLX-Serve-8bit',
                                   'width': 1280, 'height': 736, 'seed': 1, 'steps': 30,
                                   'fast': True, 'stream': True, 'preview': False, 'ref_image_size': 'match'},
            'render': {'fps': 24, 'frame_base': 5, 'frame_step': 17, 'max_frames': 328}}

    @staticmethod
    def event(kind, start, end):
        return {'label': kind, 'kind': kind, 'start': start, 'end': end, 'state': 'candidate',
                'basis': '测试音频区间', 'voice': '连续声线', 'mouth': '元音保持并自然微变', 'expression': '专注'}

    def run_plan(self):
        path = self.root / 'plan.json'
        path.write_text(json.dumps(self.plan, ensure_ascii=False), encoding='utf-8')
        return MODULE.prepare(self.master, path, self.root / 'out')

    def test_exact_continuous_pcm_and_payload(self):
        manifest = self.run_plan()
        out = self.root / 'out'
        with wave.open(str(out/'reference.wav'), 'rb') as audio:
            self.assertEqual(audio.getnchannels(), 2)
            self.assertEqual(audio.readframes(audio.getnframes()), self.pcm[9000*4:36000*4])
        request_bytes = (out/'request.json').read_bytes()
        request = json.loads(request_bytes)
        self.assertEqual(base64.b64decode(request['ref_audios'][0]), (out/'reference.wav').read_bytes())
        self.assertEqual(base64.b64decode(request['ref_images'][0]), (out/'reference-1.png').read_bytes())
        self.assertEqual(manifest['request_sha256'], hashlib.sha256(request_bytes).hexdigest())
        self.assertEqual(request['prompt'], (out/'prompt.txt').read_text())
        self.assertTrue(request['prompt'].startswith('从输出第 0 帧（0.000 秒）立即播放原唱音频 <Audio 1>'))
        self.assertIn('0.000–0.375 秒', request['prompt'])
        self.assertNotIn('ref_videos', request)
        self.assertIn('<Picture 1>：身份与场景。', request['prompt'])
        self.assertIn('<Subject 1>：画中主唱。', request['prompt'])
        self.assertIn('<d>知否？</d>', request['prompt'])
        self.assertNotIn('[Chinese]', request['prompt'])
        self.assertTrue(any('not explicitly linked' in warning for warning in manifest['warnings']))
        self.assertNotIn('first_frame_image', request)
        self.assertNotIn('words', request)
        self.assertEqual(manifest['master']['start_seconds'], 1.125)
        self.assertAlmostEqual(manifest['words'][0]['clip_start'], 0.375)
        self.assertAlmostEqual(manifest['performance'][1]['clip_end'], 3.175)
        self.assertGreater(manifest['performance'][1]['clip_end'], manifest['words'][1]['clip_end'])
        self.assertEqual(request['num_frames'], 90)
        self.assertEqual(manifest['status'], 'prepared_not_submitted')
        self.assertEqual(manifest['words'][0]['state'], 'candidate')

    def test_unknown_end_is_not_forced_release(self):
        self.plan['words'][-1]['end'] = None
        manifest = self.run_plan()
        self.assertIsNone(manifest['words'][-1]['clip_end'])
        self.assertEqual(manifest['performance'][-1]['kind'], 'release')

    def test_reject_truncated_tail_and_leave_no_package(self):
        self.plan['master_end'] = 4.0
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertFalse((self.root / 'out').exists())

    def test_reject_duplicate_word_onsets(self):
        self.plan['words'][1]['start'] = self.plan['words'][0]['start']
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_reject_lyrics_mismatch(self):
        self.plan['lyrics'] += '知否'
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_reject_wrong_master(self):
        self.plan['master_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_reject_stale_sample_range_after_tail_extension(self):
        self.plan['sample_range'] = [9000, 35000]
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertFalse((self.root / 'out').exists())

    def test_reject_insufficient_or_illegal_frames(self):
        for frames in [73, 91, 345]:
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                self.plan['render']['num_frames'] = frames
                self.run_plan()

    def test_reject_missing_singing_action(self):
        self.plan['performance'][1]['kind'] = 'breath'
        with self.assertRaises(ValueError):
            self.run_plan()

    def test_subject_picture_binding_uses_uploaded_order(self):
        (self.root / 'identity.png').write_bytes((self.root / 'ref.png').read_bytes())
        self.plan['references'].append({'path': 'identity.png', 'role': '人物定妆'})
        self.plan['subjects'] = [{'description': '画中主唱', 'picture_indices': [2]}]
        manifest = self.run_plan()
        request = json.loads((self.root / 'out/request.json').read_text())
        self.assertIn('<Picture 2>：人物定妆。', request['prompt'])
        self.assertIn('<Subject 1>：画中主唱；参考素材：<Picture 2>。', request['prompt'])
        self.assertEqual(base64.b64decode(request['ref_images'][1]), (self.root / 'identity.png').read_bytes())
        self.assertFalse(any('not explicitly linked' in warning for warning in manifest['warnings']))

    def test_reject_subject_link_to_missing_picture(self):
        self.plan['subjects'] = [{'description': '画中主唱', 'picture_indices': [2]}]
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertFalse((self.root / 'out').exists())

    def test_explicit_local_mixed_mode_and_no_overwrite(self):
        self.plan['first_frame_ref'] = 1
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertFalse((self.root / 'out').exists())
        self.plan['allow_local_mixed_conditioning'] = True
        manifest = self.run_plan()
        self.assertTrue(any('mixed-conditioning experiment' in warning for warning in manifest['warnings']))
        path = self.root / 'out/request.json'
        before = path.read_bytes()
        request = json.loads(before)
        self.assertEqual(request['first_frame_image'], request['ref_images'][0])
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
