"""Behavioral tests for the independent visual lag and picture-only shift tools."""
import os
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
from lip_sync import bounds


class EditTests(unittest.TestCase):
    def test_offset_is_total_and_duration_is_preserved(self):
        self.assertEqual(bounds(11,42,17,59), (28,59))
        self.assertEqual(bounds(11,42,-11,59), (0,31))

    def test_no_padding_or_out_of_range_edit(self):
        for offset in (18,-12):
            with self.assertRaises(ValueError):
                bounds(11,42,offset,59)
        with self.assertRaises(ValueError):
            bounds(1,1,0,60)


@unittest.skipUnless(os.environ.get('MV_TEST_LIPSYNC'), 'Run with the dedicated environment')
class SearchTests(unittest.TestCase):
    def test_delay_over_a_second_both_directions_and_sign(self):
        import numpy as np
        from lip_scan import search
        rng = np.random.default_rng(33)
        af = rng.normal(size=(220,32))
        for k in (-38,0,47):
            vf = np.roll(af,k,axis=0)
            valid = np.ones(len(vf),bool)
            q = search(vf,af,valid,60,147,75)
            self.assertEqual(q['lag25'],k)
            delayed = np.roll(af,3,axis=0)
            self.assertEqual(search(vf,delayed,valid,63,150,75)['lag25'],k-3)
            self.assertIsNone(search(vf,af,~valid,60,147,75))

    def test_conflicts_and_missing_faces_never_default_to_zero(self):
        from lip_scan import decide
        def spans(lags):
            return {s:{'lag25':v,'boundary':False,'peak':3,'margin':1.,'calibrated':True}
                    for s,v in zip(('cut','head','middle','tail','full'),lags)}
        good = spans([22,22,22,21,21])
        r = decide({'mix':good},24,[10,80],150,True)
        self.assertEqual(r['picture_advance_frames'],21)
        for m,n,ok in [({'mix':good},90,True),({},150,False),
                        ({'mix':good,'vocal':spans([22,22,22,5,21])},150,True),
                        ({'mix':spans([0,0,0,0,21])},150,True)]:
            r = decide(m,24,[10,80],n,ok)
            self.assertIsNone(r['picture_advance_frames'])
            self.assertEqual(r['status'],'review')


if __name__ == '__main__':
    unittest.main()
