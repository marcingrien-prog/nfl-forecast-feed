import unittest
from datetime import datetime,timezone,timedelta
from nfl_forecast import pregame as pg,inactive_news as news

class Snapshots(unittest.TestCase):
    def setUp(self):
        self.k=datetime(2026,12,20,18,tzinfo=timezone.utc)
        self.g=dict(game_id='2026_15_CHI_BUF',away_team='CHI',home_team='BUF',prob_home=.6,
                    home_points=24,away_points=21,intel_qb_effects={'home':{'01':.2},'away':{'02':-.1}})
        self.charts={team:{'at':(self.k-timedelta(days=3)).isoformat(),'slots':{'QB':dict(id=q,name=name)}}
                     for team,q,name in [('BUF','01','Player One'),('CHI','02','Player Two')]}
        self.article='<meta property="article:published_time" content="2026-12-20T17:00:00Z"><h1>NFL Week 15 inactives</h1><h3>Bears</h3><ul><li>QB Player Two</li></ul><h3>Bills</h3><ul><li>TE Player Three</li></ul>'
        self.u='https://www.nfl.com/news/week-15-inactives'
    def add(self,log,minutes,report=None):
        pg.record(log,self.g,self.k,self.k-timedelta(minutes=minutes),self.charts,'a','b',report)
    def test_windows(self):
        self.assertEqual([pg.stage(self.k,self.k-timedelta(minutes=m)) for m in [1441,1440,1200,119,90,0,-1]],
                         ['opening','day','day',None,'official',None,None])
    def test_official(self):
        now=self.k-timedelta(minutes=45)
        for bad in [self.article.replace('Bears','Jets'),self.article.replace('2026','2025'),self.article.replace('17:00','17:55')]:
            self.assertIsNone(news.parse(bad,self.u,self.g,self.k,now))
        self.assertIsNone(news.parse(self.article,'https://example.org/news/inactives',self.g,self.k,now))
    def test_archive(self):
        log={}
        self.add(log,1600)
        self.add(log,1500)
        self.add(log,1400)
        self.add(log,45)
        self.assertEqual(len(log[self.g['game_id']]),2)
        report=news.parse(self.article,self.u,self.g,self.k,self.k-timedelta(minutes=45))
        self.add(log,45,report)
        self.add(log,-1)
        entries=log[self.g['game_id']]
        self.assertEqual([r['stage'] for r in entries],list(pg.STAGES))
        self.assertGreater(entries[1]['scenario_home'],.6)
        self.assertNotIn('scenario_home',entries[2])
        self.assertEqual(entries[2]['inactive_roles'][0]['side'],'away')
        self.assertTrue(all(r['prob_home']==.6 for r in entries))
        schedule={self.g['game_id']:dict(gameday='2026-12-20',gametime='13:00',home_score='24',away_score='7')}
        scores=pg.settle(log,schedule,self.k+timedelta(days=1))
        self.assertEqual(len(scores['paired']),3)
        self.assertTrue(all(r['status']=='hit' for r in scores['results']))
        schedule[self.g['game_id']]['gametime']='14:00'
        self.assertFalse(pg.settle(log,schedule,self.k+timedelta(days=1))['results'])
    def test_missing(self):
        log={}
        self.charts={}
        self.add(log,1400)
        self.assertFalse(log)
        self.add(log,45)
        self.assertFalse(log)
    def test_no_future(self):
        self.charts['CHI']['at']=self.k.isoformat()
        with self.assertRaises(ValueError):self.add({},1500)
if __name__=='__main__':unittest.main()
