import unittest, tempfile, json
from datetime import datetime, timezone
from pathlib import Path
from nfl_forecast.seven import attach, KEYS

class SevenTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        (self.root/'seven').mkdir()
        self.now=datetime(2026,12,23,tzinfo=timezone.utc)
        self.data=dict(season=2026,week=16,games=[])
        self.rows={}
        for away,home in [('SEA','PHI'),('GB','CHI')]:
            i=f'2026_16_{away}_{home}'
            self.rows[i]=dict(game_id=i,**dict.fromkeys(KEYS,home))
            self.data['games'].append(dict(game_id=i,away_team=away,home_team=home,
                kickoff_utc='2026-12-27T18:00:00Z',prob_home=.614,splot_signals_v1={'points':away}))
        self.first=self.data['games'][0]
    def apply(self):
        (self.root/'seven/2026_16.json').write_text(json.dumps(self.rows))
        return attach(self.data,self.root,self.now)
    def test_round(self):
        self.assertEqual(self.apply(),2)
        self.assertEqual(self.apply(),0)
        self.assertEqual(self.first['prob_home'],.614)
        self.assertEqual(self.first['splot_signals_v1'],{'points':'SEA'})
        self.assertEqual(self.first['splot_seven_v1']['v12'],'PHI')
    def test_invalid_is_atomic(self):
        self.rows['2026_16_GB_CHI']['v5']='SEA'
        with self.assertRaises(ValueError):self.apply()
        self.assertNotIn('splot_seven_v1',self.first)
    def test_no_late_votes(self):
        self.first['kickoff_utc']=self.now.isoformat()
        self.data['games'][1]['game_type']='WC'
        self.assertEqual(self.apply(),0)
    def test_missing(self):
        self.data['week']=17
        self.assertEqual(self.apply(),0)
    def test_incomplete(self):
        del self.rows['2026_16_GB_CHI']['v12']
        with self.assertRaises(ValueError):self.apply()

if __name__=='__main__':unittest.main()