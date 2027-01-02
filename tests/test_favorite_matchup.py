import unittest
from nfl_forecast.matchup_study import FIELDS, profiles, describe, models, risk_ranking


def schedule_row(week,day,home="A",away="B"):
    return {"game_id":f"2020_{week:02}_{away}_{home}","season":"2020","week":str(week),
            "game_type":"REG","gameday":day,"gametime":"13:00","home_team":home,"away_team":away,
            "home_score":"24","away_score":"10"}


def pbp_row(v):
    return dict({k:v for k in FIELDS},turnovers=1,hit_or_sack_plays=3)


class MatchupTests(unittest.TestCase):
    def test_future_and_same_round_never_enter_features(self):
        games=[schedule_row(1,"2020-09-06"),schedule_row(2,"2020-09-13"),
               schedule_row(3,"2020-09-20")]
        base={g["game_id"]:dict(game_id=g["game_id"],season=2020,prob_home=.65,outcome_home=1.) for g in games}
        pbp={(g["game_id"],t):pbp_row(.1 if t=="A" else .4) for g in games for t in ("A","B")}
        rows=profiles(games,pbp,base)
        self.assertEqual(rows[0]["prior_games"],[0,0])
        self.assertEqual(rows[1]["prior_games"],[1,1])
        self.assertEqual(rows[2]["prior_games"],[2,2])
        pbp[(games[-1]["game_id"],"A")]=pbp_row(99)
        new=profiles(games,pbp,base)
        self.assertEqual([r["features"] for r in rows],[r["features"] for r in new])
        self.assertNotEqual(rows[-1]["observed"],new[-1]["observed"])

    def test_cutoff_delayed_game(self):
        games=[schedule_row(1,"2020-09-10"),schedule_row(2,"2020-09-11")]
        base={g["game_id"]:dict(game_id=g["game_id"],season=2020,prob_home=.65,outcome_home=1.) for g in games}
        pbp={(g["game_id"],t):pbp_row(.1) for g in games for t in ("A","B")}
        self.assertEqual(profiles(games,pbp,base)[1]["prior_games"],[0,0])

    def test_hit_and_miss_group_and_favorite_direction(self):
        common=dict(prob_home=.3,pbp_logistic=.7,hybrid_logistic=.3,hybrid_tree=.3,
                    features=[1.]*26,observed={"pass_epa":.4})
        x=describe([dict(common,outcome_home=0.),dict(common,outcome_home=1.)])
        self.assertEqual(x["hit"]["n"],1)
        self.assertEqual(x["miss"]["n"],1)
        self.assertEqual(x["hit"]["postgame_favorite_minus_opponent"]["pass_epa"],-.4)
        self.assertEqual(x["miss"]["challenger_disagrees"]["pbp_logistic"],1)

    def test_equal_coverage_risk_ranking(self):
        rows=[dict(game_id=str(i),prob_home=.72+i*.001,pbp_logistic=.8-i*.05,
                   hybrid_logistic=.75,hybrid_tree=.75,outcome_home=float(i<8)) for i in range(10)]
        x=risk_ranking(rows)["0.7-1.0"]["alerts"]["0.2"]
        self.assertEqual(x["prob_home"]["alerts"],2)
        self.assertEqual(x["pbp_logistic"]["alerts"],2)
        self.assertEqual(x["prob_home"]["caught_losses"],0)
        self.assertEqual(x["pbp_logistic"]["caught_losses"],2)
        self.assertEqual(x["pbp_logistic"]["false_alarms"],0)

    def test_model_outputs_finite(self):
        rows=[dict(features=[float(i%3)]*26,prob_home=.55,outcome_home=float(i%2)) for i in range(120)]
        result=models(rows,rows[:2])
        for r in result:
            for k in ("pbp_logistic","hybrid_logistic","hybrid_tree"):
                self.assertTrue(0<r[k]<1)

if __name__=="__main__":
    unittest.main()
