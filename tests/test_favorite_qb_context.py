import unittest
from datetime import datetime, timezone

from nfl_forecast.qb_context import contrast, rows_for_study, review, summarize


def game(week,day,player="A",year=2025):
    return dict(game_id=str(week),season=str(year),week=str(week),game_type="REG",
                home_team="H",away_team="V",home_score="23",away_score="17",
                gameday=f"{year}-10-{day:02}",gametime="14:00",home_qb_id=player,away_qb_id="B")


def run(games,plays=None,charts=None):
    base={g["game_id"]:dict(prob_home=.75,outcome_home=1.) for g in games}
    return rows_for_study(games,base,plays or {},charts or {})


class ContextTests(unittest.TestCase):
    def test_incoming_does_not_change_pre_game_delta(self):
        games=[game(1,1),game(2,8,"C")]
        early=datetime(2025,10,7,10,tzinfo=timezone.utc)
        late=datetime(2025,10,8,17,tzinfo=timezone.utc)
        charts={2025:{"H":[(early,"C"),(late,"D")]}}
        plays={("1","H"):[("A",20.,140),("C",1.,105)],("2","H"):[("C",-100,110)]}
        a=run(games,plays,charts)[1]["favorite"]
        games[-1]["home_qb_id"]="D"
        plays[("2","H")]=[("D",250,130)]
        b=run(games,plays,charts)[1]["favorite"]
        self.assertEqual(a["chart"],"C")
        self.assertEqual(a["chart_vs_prior"],"lower")
        self.assertEqual(a["chart_delta"],b["chart_delta"])
        self.assertNotEqual(a["first_passer"],b["first_passer"])

    def test_small_sample_is_unknown_strength(self):
        self.assertEqual(contrast({"A":[(1,150)],"B":[(-20,17)]},"A","B"),("limited_history",None))

    def test_delay_and_familiarity(self):
        rows=run([game(1,1),game(2,3,"C"),game(3,10),game(4,17,"C")])
        self.assertIsNone(rows[1]["favorite"]["changed"])
        self.assertEqual(rows[3]["favorite"]["prior_six_incoming"],1)
        self.assertIn("returning_to_team_in_last_six",review(rows)["prior_familiarity_earlier"])

    def test_unknown_starter_and_tie(self):
        self.assertEqual(summarize([dict(lost=None,confidence=.9)])["n"],0)
        self.assertIsNone(run([game(1,1)])[0]["favorite"]["changed"])


if __name__=="__main__":
    unittest.main()
