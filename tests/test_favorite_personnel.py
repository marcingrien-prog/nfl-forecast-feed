import unittest
from datetime import datetime, timezone
from nfl_forecast.personnel_charts import prepare, as_of

from nfl_forecast.personnel_inputs import ngs_index, line_index
from nfl_forecast.personnel_study import create_rows, paired, warnings, observed_changes


def game(w, date, qb="Q", year=2025):
    return dict(game_id=f"{year}_{w:02}_A_H",home_team="H",away_team="A",game_type="REG",
                gameday=date,gametime="13:00",season=year,week=w,home_qb_id=qb,away_qb_id="Z",
                home_score="20",away_score="10")


def calculate(games):
    base={g["game_id"]:dict(season=g["season"],prob_home=.72,outcome_home=1.) for g in games}
    weeks={(2025,w,"Q"):(30,5,2.4) for w in range(1,5)}
    weeks[(2025,2,"B")]=(30,-15,2.9)
    lines={(g["game_id"],t):list("ABCDE") for g in games for t in ("H","A")}
    return create_rows(games,base,weeks,lines,{})


class PersonnelTests(unittest.TestCase):
    def test_chart_cutoff_and_uncertain_starter(self):
        def row(day,pid):
            return dict(team="X",pos_abb="QB",pos_rank=1,gsis_id=pid,
                        dt=f"2026-10-{day:02}T12:00:00Z")
        snap=prepare([row(1,"A"),row(3,"B"),row(3,"C"),row(7,"D")])
        self.assertEqual(as_of(snap,"X",datetime(2026,10,2,tzinfo=timezone.utc)),"A")
        self.assertIsNone(as_of(snap,"X",datetime(2026,10,4,tzinfo=timezone.utc)))
        self.assertIsNone(as_of(snap,"X",datetime(2026,10,30,tzinfo=timezone.utc)))

    def test_summaries_excluded(self):
        q=dict(season=2025,season_type="REG",player_gsis_id="A",attempts=25,
               completion_percentage_above_expectation=8,avg_time_to_throw=2.7)
        data=ngs_index([dict(q,week=0),dict(q,week=1),dict(q,week=3,season_type="POST")])
        self.assertEqual(list(data),[(2025,1,"A")])

    def test_top_five_and_alias(self):
        data=[dict(game_id="g",team="OAK",position="OT",pfr_player_id=str(i),offense_snaps=i)
              for i in range(1,7)]
        self.assertEqual(line_index(data)[("g","LV")],("6","5","4","3","2"))
        self.assertFalse(line_index(data[:4]))

    def test_starter_change_does_not_leak_into_current_inputs(self):
        games=[game(1,"2025-09-07"),game(2,"2025-09-14"),game(3,"2025-09-21")]
        before=calculate(games)
        games[1]["home_qb_id"]="B"
        after=calculate(games)
        self.assertEqual(before[1]["combined_x"],after[1]["combined_x"])
        self.assertNotEqual(before[2]["combined_x"],after[2]["combined_x"])
        self.assertTrue(after[1]["home_switch"])
        self.assertTrue(after[2]["line_both"])

    def test_48h_delay_and_season_reset(self):
        rows=calculate([game(1,"2025-09-07"),game(2,"2025-09-09"),game(1,"2026-09-04",year=2026)])
        self.assertTrue(all(not any(r["combined_x"]) for r in rows))

    def test_paired_versus_baseline(self):
        a=dict(prob_home=.2,qb=.7,outcome_home=1.,home_switch=False,away_switch=True)
        b=dict(a,outcome_home=0.)
        c=dict(a,outcome_home=.5)
        self.assertEqual(paired([a,b,c],"qb"),dict(fixed=1,spoiled=1,net=0))
        self.assertEqual(observed_changes([a,b,c])["favorite"]["losses"],1)

    def test_same_week_budget_and_tie(self):
        rows=[dict(game_id=str(i),season=2025,week=1,prob_home=.8,qb=.6+i*.05,
                   outcome_home=.5 if i==0 else 1.) for i in range(5)]
        self.assertEqual(warnings(rows,"qb",True),dict(n=1,caught=0,false_alarms=0,ties=1))


if __name__=="__main__":
    unittest.main()
