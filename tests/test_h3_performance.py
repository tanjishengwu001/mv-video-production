"""新版 mv-h3-performance-plan-v1（演唱／对白）的准备脚本测试。"""

import base64
import copy
import importlib.util
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('h3_performance', SKILL / 'scripts/prepare-h3-performance.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
EXAMPLES = SKILL / 'assets/examples'
SCHEMA = json.loads((SKILL / 'assets/h3-plan.schema.json').read_text(encoding='utf-8'))
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jcXQAAAAASUVORK5CYII=')


class PerformancePlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.master = self.root / 'master.wav'
        # 20 秒、8 kHz 单声道，覆盖示例计划使用的 12–16.5 秒窗口。
        with wave.open(str(self.master), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(8000)
            output.writeframes(b''.join(struct.pack('<h', i % 8000) for i in range(160000)))
        (self.root / 'refs').mkdir()
        self.counter = 0

    def load(self, name):
        plan = json.loads((EXAMPLES / name).read_text(encoding='utf-8'))
        plan['master_sha256'] = MODULE.file_hash(self.master)
        for ref in plan['references']:
            (self.root / ref['path']).write_bytes(PNG)
        return plan

    def run_plan(self, plan):
        self.counter += 1
        path = self.root / f'plan-{self.counter}.json'
        path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        out = self.root / f'out-{self.counter}'
        manifest = MODULE.prepare(self.master, path, out)
        return manifest, json.loads((out / 'request.json').read_text(encoding='utf-8'))

    # —— 示例计划本身必须可以直接通过 ——
    def test_singing_example_prepares(self):
        manifest, request = self.run_plan(self.load('h3-singing-plan.example.json'))
        self.assertEqual(manifest['schema'], 'mv-h3-performance-package-v1')
        self.assertEqual(manifest['mode'], 'singing')
        self.assertIn('<Subject 1>（主唱林夏）唱（第一段主歌第 1 遍）：<d>知否，知否</d>', request['prompt'])
        self.assertIn('否：1.360 秒起，结束随实际声线（候选）。', request['prompt'])
        self.assertNotIn('[Chinese]', request['prompt'])
        self.assertEqual(manifest['status'], 'prepared_not_submitted')

    def test_audio_starts_before_performance_and_edit_range_stays_out(self):
        plan = self.load('h3-singing-plan.example.json')
        plan['master_end'] = 17.25
        plan['edit_range'] = [0.292, 2.125]
        plan['words'][0]['start'] = 12.629
        plan['words'][0]['end'] = 12.65
        plan['performance'][0]['end'] = 12.629
        plan['performance'][1]['start'] = 12.629
        manifest, request = self.run_plan(plan)
        text = request['prompt']
        self.assertTrue(text.startswith('从输出第 0 帧（0.000 秒）立即播放原唱音频 <Audio 1>'))
        self.assertEqual(len(request['ref_audios']), 1)
        self.assertEqual(len(request['ref_images']), 2)
        self.assertNotIn('ref_videos', request)
        self.assertNotIn('<Video', text)
        self.assertNotIn('0.292', text)
        self.assertNotIn('2.125', text)
        self.assertLess(text.index('0.000–0.629 秒'),text.index('0.629–1.360 秒'))
        self.assertLess(text.index('0.629–1.360 秒'),text.index('<Picture 1>'))
        self.assertEqual(text.count('0.000–0.629 秒'),1)
        self.assertIn('多出的 0.625 秒只留在片尾',text)
        self.assertEqual(manifest['render']['num_frames'],141)
        self.assertEqual(manifest['audio']['leading_silence_added_samples'],0)
        self.assertEqual(manifest['prompt_sha256'], MODULE.digest(text.encode()))
        self.assertEqual(base64.b64decode(request['ref_audios'][0]),
                         (self.root / 'out-1/reference.wav').read_bytes())

    def test_first_frame_vocal_does_not_invent_a_lead_in(self):
        plan = self.load('h3-singing-plan.example.json')
        plan['performance'].pop(0)
        plan['performance'][0]['start'] = plan['master_start']
        plan['words'][0]['start'] = plan['master_start']
        _, request = self.run_plan(plan)
        self.assertIn('第 0 帧直接接住原声',request['prompt'])
        self.assertNotIn('尚未唱字',request['prompt'])

    def test_no_unprovided_media_in_singing_request(self):
        plan = self.load('h3-singing-plan.example.json')
        plan['camera'] = 'Follow <Video 1>.'
        with self.assertRaisesRegex(ValueError,'missing video reference'):
            self.run_plan(plan)
        self.assertFalse((self.root / 'out-1').exists())

    def test_dialogue_example_prepares_with_overlapping_speakers(self):
        manifest, request = self.run_plan(self.load('h3-dialogue-plan.example.json'))
        prompt = request['prompt']
        self.assertEqual(manifest['mode'], 'dialogue')
        self.assertIn('<Subject 2>（周远）说（本场第 2 句，压着林夏句尾抢话）：<d>会的。</d>', prompt)
        self.assertIn('第 2 句（<Subject 2>）：', prompt)
        self.assertIn('<Subject 1> 林夏听答', prompt)
        self.assertIn('只有正在发声的人物张口', prompt)
        self.assertEqual([w['line'] for w in manifest['words']], [1] * 6 + [2] * 2)
        self.assertEqual({e['subject'] for e in manifest['performance']}, {1, 2})
        self.assertFalse(any(k.startswith('_') for e in manifest['performance'] for k in e))
        self.assertEqual(request['num_frames'], 73)

    # —— 结构校验 ——
    def test_reject_same_speaker_overlap(self):
        plan = self.load('h3-dialogue-plan.example.json')
        plan['performance'][1]['start'] = 13.40  # 林夏的聆听区间压进她自己的说话区间
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_reject_onset_inside_other_speakers_interval(self):
        plan = self.load('h3-dialogue-plan.example.json')
        plan['words'][6].update(start=12.50, end=12.60)  # 周远的字落在他自己的聆听区间
        plan['words'][7].update(start=12.61, end=12.70)
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_reject_singing_kind_in_dialogue(self):
        plan = self.load('h3-dialogue-plan.example.json')
        plan['performance'][0]['kind'] = 'sustain'
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_reject_missing_line_index_with_several_lines(self):
        plan = self.load('h3-dialogue-plan.example.json')
        del plan['words'][0]['line']
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_reject_line_text_mismatch(self):
        plan = self.load('h3-dialogue-plan.example.json')
        plan['lines'][1]['text'] = '会的会的。'
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_reject_missing_event_subject_with_two_people(self):
        plan = self.load('h3-dialogue-plan.example.json')
        del plan['performance'][2]['subject']
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_reject_line_without_subject_when_subjects_declared(self):
        plan = self.load('h3-dialogue-plan.example.json')
        del plan['lines'][0]['subject']
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    def test_auto_subjects_without_identity_pictures(self):
        plan = self.load('h3-dialogue-plan.example.json')
        del plan['subjects']
        for line in plan['lines']:
            del line['subject']
        manifest, request = self.run_plan(plan)
        self.assertIn('<Subject 1>：林夏。', request['prompt'])
        self.assertIn('<Subject 2>：周远。', request['prompt'])
        self.assertTrue(any('not linked' in w for w in manifest['warnings']))

    def test_invalid_mode(self):
        plan = self.load('h3-singing-plan.example.json')
        plan['mode'] = 'rap'
        with self.assertRaises(ValueError):
            self.run_plan(plan)

    # —— Schema 与脚本常量保持一致 ——
    def test_schema_matches_script_constants(self):
        defs = SCHEMA['$defs']
        perf = defs['performancePlan']
        self.assertEqual(set(perf['then']['properties']['performance']['items']['properties']['kind']['enum']),
                         MODULE.MODE_KINDS['singing'])
        self.assertEqual(set(perf['else']['properties']['performance']['items']['properties']['kind']['enum']),
                         MODULE.MODE_KINDS['dialogue'])
        legacy_kinds = defs['legacySingingPlan']['properties']['performance']['items']['properties']['kind']['enum']
        self.assertEqual(set(legacy_kinds), MODULE.KINDS)
        self.assertEqual(set(defs['requestParameters']['required']), MODULE.PARAMS)
        self.assertEqual(set(defs['state']['enum']), set(MODULE.STATES))
        self.assertTrue(set(MODULE.PERFORMANCE_TEXT_KEYS) <= set(perf['required']))
        self.assertTrue(set(MODULE.LEGACY_TEXT_KEYS) <= set(defs['legacySingingPlan']['required']))

    def test_examples_satisfy_schema(self):
        try:
            import jsonschema
        except ImportError:
            # 无 jsonschema 时退化为检查必填字段。
            for name in ('h3-singing-plan.example.json', 'h3-dialogue-plan.example.json'):
                plan = json.loads((EXAMPLES / name).read_text(encoding='utf-8'))
                missing = set(SCHEMA['$defs']['performancePlan']['required']) - set(plan)
                self.assertFalse(missing, f'{name} 缺少 {missing}')
            return
        for name in ('h3-singing-plan.example.json', 'h3-dialogue-plan.example.json'):
            jsonschema.validate(json.loads((EXAMPLES / name).read_text(encoding='utf-8')), SCHEMA)

    def test_legacy_alias_entrypoint(self):
        result = subprocess.run([sys.executable, str(SKILL / 'scripts/prepare-h3-singing.py'), '--help'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('--plan', result.stdout)

    def test_legacy_example_shape_still_supported(self):
        plan = self.load('h3-singing-plan.example.json')
        legacy = copy.deepcopy(plan)
        legacy['schema'] = 'mv-h3-singing-plan-v1'
        for key in ('mode', 'language', 'lines'):
            legacy.pop(key)
        legacy.update(lyrics='知否，知否', occurrence='第一段主歌第 1 遍', singer='主唱林夏')
        for event in legacy['performance']:
            event.pop('subject')
        manifest, request = self.run_plan(legacy)
        self.assertEqual(manifest['schema'], 'mv-h3-singing-package-v1')
        self.assertIn('<d>知否，知否</d>', request['prompt'])


if __name__ == '__main__':
    unittest.main()
