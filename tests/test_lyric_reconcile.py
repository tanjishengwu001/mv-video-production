import importlib.util
import json
import shutil
import subprocess
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('reconcile', SKILL / 'scripts/reconcile-lyric-timing.py')
reconcile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reconcile)
builder_spec = importlib.util.spec_from_file_location('build_lyric_review', SKILL / 'scripts/build-lyric-review.py')
builder = importlib.util.module_from_spec(builder_spec)
builder_spec.loader.exec_module(builder)


def candidate(start, end, score=.5, grouped=False, group_id=None):
    return {'start': start, 'end': end, 'score': score, 'grouped': grouped, 'group_id': group_id}


class ReconcileTests(unittest.TestCase):
    def test_two_models_grouped_are_split_as_unverified_estimates(self):
        words = [{'text': t, 'primary': candidate(1, 1.4, grouped=True, group_id=7),
                  'secondary': candidate(1.02, 1.42, grouped=True, group_id=8), 'tertiary': None}
                 for t in ('不', '到')]
        result = reconcile.reconcile_phrase({'start': .8, 'words': words}, None)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]['end'], result[1]['start'])
        self.assertLess(result[0]['start'], result[1]['start'])
        self.assertEqual(result[0]['method'], 'group_equal_split')
        self.assertIn('需听审', result[0]['note'])

    def test_repeated_words_can_fall_back_to_ordered_third_source(self):
        words = [{'text': t, 'primary': candidate(5, 5, 0), 'secondary': candidate(4.9, 4.9, 0),
                  'tertiary': candidate(5+i*.3, 5.2+i*.3)} for i,t in enumerate(('知','否','知','否'))]
        result = reconcile.reconcile_phrase({'start': 5, 'words': words}, None)
        self.assertEqual([x['start'] for x in result], [5, 5.3, 5.6, 5.9])
        self.assertTrue(all(x['sources'] == ['tertiary'] for x in result))

    def test_coarse_phrase_start_does_not_override_or_clip_earlier_candidates(self):
        words = [{'text': '天', 'primary': candidate(9.80, 10.36),
                  'secondary': candidate(9.82, 10.32), 'tertiary': candidate(10.16, 10.39)}]
        result = reconcile.reconcile_phrase({'start': 10.0, 'words': words}, None)
        self.assertAlmostEqual(result[0]['start'], 9.81)
        self.assertEqual(result[0]['sources'], ['primary', 'secondary'])
        self.assertIn('不能仅凭窗口选择', result[0]['note'])

        words[0].update(secondary=None, tertiary=None)
        result = reconcile.reconcile_phrase({'start': 10.0, 'words': words}, None)
        self.assertAlmostEqual(result[0]['start'], 9.80)
        self.assertIn('扩大试听范围', result[0]['note'])

    def test_silent_tail_is_an_estimate_and_is_not_counted_as_certified(self):
        words = [{'text': '渡', 'start': 1.0, 'end': 2.0, 'method': 'source_fallback',
                  'sources': ['primary'], 'note': '待审。'}]
        envelope = {'step': .02, 'values': [0]*50 + [.05]*10 + [0]*40}
        reconcile.trim_silent_tails(words, envelope)
        self.assertAlmostEqual(words[0]['end'], 1.26)
        self.assertIn('须听审', words[0]['note'])

    def test_reconciled_estimates_must_match_master_and_stay_unverified(self):
        project = {'audio': [{'sha256':'abc'}], 'duration': 5,
                   'phrases': [{'index':1,'lyric':'字','words':[{'text':'字','state':'auto'}]}]}
        estimates = {'schema':'mv-lyric-estimates-v1','master_sha256':'abc','phrases':[
            {'index':1,'lyric':'字','words':[{'text':'字','start':1,'end':2,'method':'consensus'}]}]}
        builder.apply_estimates(project, estimates)
        self.assertEqual(project['phrases'][0]['words'][0]['state'], 'estimated')
        self.assertEqual(project['phrases'][0]['words'][0]['start'], 1)
        estimates['master_sha256']='wrong'
        with self.assertRaises(ValueError):
            builder.apply_estimates(project, estimates)

    @unittest.skipUnless(shutil.which('node'), 'node required')
    def test_upgrade_preserves_manual_edits_but_replaces_old_auto(self):
        html = (SKILL / 'assets/lyric-review.html').read_text()
        body = html.split('function restore(data,{upgradeAuto=false}={}){', 1)[1].split('\nfunction flagged', 1)[0]
        function = 'function restore(data,{upgradeAuto=false}={}){' + body
        script = '''
const states={auto:'auto',estimated:'estimated',missing:'missing',edited:'edited',verified:'verified'};
const project={timeline_revision:'new',duration:10,audio:[{sha256:'x'}],phrases:[{index:1,words:[
 {text:'甲',start:1,end:2,state:'estimated'}, {text:'乙',start:2,end:3,state:'estimated'}]}]};
''' + function + '''
const saved={schema:'mv-lyric-timing-v1',audio:[{sha256:'x'}],phrases:[{index:1,words:[
 {text:'甲',start:0,end:.5,state:'auto'}, {text:'乙',start:2.1,end:3.1,state:'edited'}]}]};
restore(saved,{upgradeAuto:true});
if(project.phrases[0].words[0].start!==1 || project.phrases[0].words[1].start!==2.1)process.exit(1);
'''
        subprocess.run(['node', '-e', script], check=True)


if __name__ == '__main__':
    unittest.main()
