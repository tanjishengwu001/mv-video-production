import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / 'scripts' / 'build-lyric-review.py'
spec = importlib.util.spec_from_file_location('lyric_review', SCRIPT)
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
converter_spec = importlib.util.spec_from_file_location('suno_alignment', SKILL / 'scripts/convert-suno-alignment.py')
suno_alignment = importlib.util.module_from_spec(converter_spec)
converter_spec.loader.exec_module(suno_alignment)


class TimingMappingTests(unittest.TestCase):
    def test_grouped_characters_are_not_given_invented_boundaries(self):
        tokens, candidates = review.assign('不到', [
            {'word': '不到', 'start': 1.0, 'end': 1.8, 'probability': 0.7},
        ])
        self.assertEqual(tokens, ['不', '到'])
        self.assertEqual([(v['start'], v['end']) for v in candidates], [(1.0, 1.8)] * 2)
        self.assertTrue(all(v['grouped'] for v in candidates))
        self.assertEqual(candidates[0]['group_id'], candidates[1]['group_id'])

    def test_repeated_lyrics_are_matched_in_order_and_missing_stays_missing(self):
        plan = {'clips': [{'index': 1, 'lyric': '知否？知否？吗', 'start': 0, 'end': 3}]}
        primary = {'clips': [{'index': 1, 'words': [
            {'word': '知', 'start': .1, 'end': .4},
            {'word': '否', 'start': .4, 'end': .8},
            {'word': '知', 'start': 1.1, 'end': 1.4},
            {'word': '否', 'start': 1.4, 'end': 1.8},
        ]}]}
        words = review.make_phrases(plan, primary, None)[0]['words']
        self.assertEqual([w['start'] for w in words], [.1, .4, 1.1, 1.4, None])
        self.assertEqual(words[-1]['state'], 'missing')

    def test_suno_alignment_keeps_homophones_and_multiword_tokens_uncertain(self):
        plan = {'clips': [{'index': 1, 'lyric': '喝不到', 'start': 0, 'end': 3}]}
        source = {'status': 'complete', 'words': [
            {'word': '呵', 'start_s': .2, 'end_s': .4, 'success': True},
            {'word': '不到', 'start_s': .6, 'end_s': 1.2, 'success': True},
        ]}
        third = suno_alignment.convert(source, plan)
        primary = {'clips': [{'index': 1, 'words': []}]}
        words = review.make_phrases(plan, primary, None, third)[0]['words']
        self.assertIsNone(words[0]['tertiary'])
        self.assertTrue(words[1]['tertiary']['grouped'])
        self.assertEqual(words[1]['tertiary']['start'], words[2]['tertiary']['start'])

    @unittest.skipUnless(shutil.which('node'), 'node required')
    def test_unpopulated_template_keeps_single_placeholder_and_warns(self):
        html = (SKILL / 'assets/lyric-review.html').read_text(encoding='utf-8')
        self.assertEqual(html.count('__PROJECT_DATA__'), 1)
        guard = html.split('"use strict";\n', 1)[1].split('\nconst project=', 1)[0]
        script = '''
let prepended=null,mainHidden=false;
const header={prepend(el){prepended=el}},main={set hidden(v){mainHidden=v}};
const document={
  getElementById(){return {textContent:'__PROJECT_'+'DATA__'}},
  createElement(){return {style:{}}},
  querySelector(s){return s==='header'?header:main}
};
let threw=false;
try{''' + guard + '''}catch(e){threw=true}
if(!threw||!mainHidden||!prepended?.textContent?.includes('空白模板'))process.exit(1);
'''
        subprocess.run(['node', '-e', script], check=True)

    @unittest.skipUnless(shutil.which('node'), 'node required')
    def test_exact_tenth_second_is_not_a_greater_than_tenth_warning(self):
        html = (SKILL / 'assets/lyric-review.html').read_text()
        body = html.split('function flagged(w){', 1)[1].split('\nfunction candidateText', 1)[0]
        script = 'function flagged(w){' + body + '''
const first={start:32.10,end:32.30};
const equal={start:32.20,end:32.40};
const more={start:32.21,end:32.41};
if(flagged({primary:first,secondary:equal}).some(x=>x.includes('相差')))process.exit(1);
if(!flagged({primary:first,secondary:more}).some(x=>x.includes('相差')))process.exit(2);
'''
        subprocess.run(['node', '-e', script], check=True)

    @unittest.skipUnless(shutil.which('node'), 'node required')
    def test_third_candidate_gets_its_own_visual_row(self):
        html = (SKILL / 'assets/lyric-review.html').read_text()
        flags = 'function flagged(w){' + html.split('function flagged(w){', 1)[1].split('\nfunction candidateText', 1)[0]
        detail = 'function drawDetail(){' + html.split('function drawDetail(){', 1)[1].split('\nfunction draw(){', 1)[0]
        script = '''
let painted=[];
const ctx={clearRect(){},fillRect(x,y,w,h){painted.push([y,this.fillStyle])},fillText(){},
           strokeRect(){},beginPath(){},moveTo(){},lineTo(){},stroke(){}};
const detail={},canvasSize=()=>[ctx,900,302],drawWave=()=>{},masterTime=()=>0;
const viewStart=0,viewSpan=12,activeSource=0,line=0,word=0;
const row={text:'字',start:1,end:2,state:'auto',primary:{start:1,end:2},
           secondary:{start:1,end:2},tertiary:{start:1,end:2}};
const project={phrases:[{words:[row]}]};
''' + flags + '\n' + detail + '''
drawDetail();
if(!painted.some(([y,color])=>y===164&&color==='#a381ae'))process.exit(1);
if(!painted.some(([y,color])=>y===206&&color==='#d5ae6c'))process.exit(2);
if(!painted.some(([y,color])=>y===248&&color==='#6991b1'))process.exit(3);
'''
        subprocess.run(['node', '-e', script], check=True)

    @unittest.skipUnless(shutil.which('node'), 'node required')
    def test_spectrogram_marks_each_sources_actual_interval(self):
        html = (SKILL / 'assets/lyric-review.html').read_text()
        function = 'function drawCandidateBoundaries(ctx,w,h){' + html.split(
            'function drawCandidateBoundaries(ctx,w,h){', 1)[1].split('\nfunction drawSpectrogram', 1)[0]
        script = '''
const marks=[];let origin;
const ctx={setLineDash(){},beginPath(){},moveTo(x){origin=x},lineTo(){},
           stroke(){marks.push([this.strokeStyle,origin])}};
const viewStart=10,viewSpan=4,current=()=>({
  primary:{start:10.5,end:11},secondary:{start:10.8,end:11.2},
  tertiary:{start:10.4,end:11.4,grouped:true}});
''' + function + '''
drawCandidateBoundaries(ctx,400,100);
const expected=[['#e7b5ff',50],['#e7b5ff',100],['#ffe08b',80],['#ffe08b',120],['#9fd8ff',40],['#9fd8ff',140]];
if(marks.length!==expected.length)process.exit(1);
for(let i=0;i<marks.length;i++)
  if(marks[i][0]!==expected[i][0]||Math.abs(marks[i][1]-expected[i][1])>.001)process.exit(2);
'''
        subprocess.run(['node', '-e', script], check=True)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg and ffprobe required')
class ReviewPageIntegrationTests(unittest.TestCase):
    def test_audio_and_candidates_are_packaged_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            audio = base / 'master.wav'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                            'sine=frequency=440:duration=2', str(audio)], check=True)
            plan = {'clips': [{'index': 1, 'lyric': '知否', 'start': 0, 'end': 2}]}
            model = {'clips': [{'index': 1, 'words': [
                {'word': '知', 'start': .2, 'end': .6},
                {'word': '否', 'start': .7, 'end': 1.1},
            ]}]}
            (base / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False))
            (base / 'model.json').write_text(json.dumps(model, ensure_ascii=False))
            output = base / 'review.html'
            command = [sys.executable, str(SCRIPT), '--audio', str(audio), '--vocals', str(audio), '--plan',
                       str(base / 'plan.json'), '--primary', str(base / 'model.json'), '--tertiary', str(base / 'model.json'),
                       '--output', str(output)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            html = output.read_text()
            payload = re.search(r'<script id="project" type="application/json">(.*?)</script>', html, re.S)
            data = json.loads(payload.group(1))
            self.assertEqual(data['audio'][0]['sha256'], hashlib.sha256(audio.read_bytes()).hexdigest())
            self.assertEqual((base / 'review.assets' / 'master.wav').read_bytes(), audio.read_bytes())
            for index, track in enumerate(data['audio']):
                self.assertEqual(track['spectrogram']['sample_rate'], 16000)
                self.assertTrue(track['spectrogram']['flux']['points'])
                self.assertTrue((base / 'review.assets' / 'spectrogram' / f'track-{index}-000.png').is_file())
            with wave.open(str(base / 'review.assets' / 'vocals-16k-mono.wav')) as vocal:
                self.assertEqual((vocal.getnchannels(), vocal.getframerate()), (1, 16000))
            self.assertEqual([w['state'] for w in data['phrases'][0]['words']], ['auto', 'auto'])
            self.assertEqual(data['phrases'][0]['words'][0]['tertiary']['start'], .2)
            before = output.read_bytes()
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(output.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
