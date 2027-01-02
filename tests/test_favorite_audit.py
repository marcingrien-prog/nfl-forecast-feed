import copy
import unittest
from datetime import datetime, timezone
from nfl_forecast.favorite_audit import compare, reconstruct_history, roster_signals, score, signals

BEFORE = "2026-12-16T19:00:00+00:00"
FIRST = "2026-12-18T01:15:00+00:00"
KICK = "2026-12-20T18:00:00+00:00"

def archived(p=.504):
    return {"game_id":"g","season":2026,"week":15,"home_team":"H","away_team":"A",
            "recorded_utc":BEFORE,"week_first_kickoff_utc":FIRST,
            "baseline":{"prob_home":p,"home_points":23,"away_points":24},
            "components":{"elo":.519,"situational":.475}}

def settled(p=.504, status="miss", h=14,a=35):
    return {"game_id":"g","season":2026,"week":15,"home_team":"H","away_team":"A",
            "prob_home":p,"status":status,"home_score":h,"away_score":a}

def roster(capture="2026-12-20T17:50:00+00:00"):
    return {"stage":"official","recorded_utc":capture,"kickoff_utc":KICK,
            "official":{"url":"https://example.com","published_utc":"2026-12-20T16:30:00+00:00"},
            "inactive_roles":[{"side":"away","role":"QB","name":"Example"}]}

class AuditTests(unittest.TestCase):
    def test_conflicting_components_and_points(self):
        r=signals(.504,.519,.475,-.04)
        self.assertIn("near_coin_flip",r["flags"])
        self.assertIn("components_no_consensus",r["flags"])
        self.assertIn("point_model_no_consensus",r["flags"])

    def test_missing_components_not_consensus(self):
        r=signals(.8,None,.8,5)
        self.assertIsNone(r["component_consensus"])
        self.assertIn("missing_components",r["flags"])

    def test_conflicting_qb(self):
        r=roster_signals([roster()],datetime.fromisoformat(BEFORE))
        self.assertIn("official_inactive_projected_qb",r["flags"])

    def test_exclude_post_kickoff(self):
        r=roster_signals([roster("2026-12-20T18:01:00+00:00")],datetime.fromisoformat(BEFORE))
        self.assertEqual(r["rejected"],1)
        self.assertIsNone(r["official"])

    def test_exclude_future_source(self):
        s=roster()
        s["official"]["published_utc"]="2026-12-20T17:59:00+00:00"
        r=roster_signals([s],datetime.fromisoformat(BEFORE))
        self.assertIsNone(r["official"])

    def test_audit_error_decomposition(self):
        r=compare([archived()],[settled()])[0]
        self.assertEqual((r["favorite_point_error"],r["opponent_point_error"]),(-9,11))
        self.assertEqual(r["actual_favorite_margin"],-21)
        self.assertEqual(score([r],.6,"threshold")["selected"],0)

    def test_reject_modified_archival_prob(self):
        with self.assertRaises(ValueError):
            compare([archived()],[settled(.7)])

    def test_reject_late_archival_record(self):
        a=archived()
        a["recorded_utc"]=FIRST
        with self.assertRaises(ValueError):
            compare([a],[settled()])

    def test_ties_count_separately_and_in_win_rate(self):
        r=compare([archived(.75)],[settled(.75,"tie",13,13)])[0]
        s=score([r],.7,"threshold")
        self.assertEqual((s["ties"],s["losses"],s["hits"]),(1,0,0))
        self.assertIsNone(s["accuracy_excluding_ties"])
        self.assertEqual(s["win_rate_including_ties"],0)

    def test_history_does_not_use_test_season_outcomes(self):
        history=[dict(game_id=str(i), season=2005,prob_elo=.55,prob_home=.75,
                      outcome_home=1.,home_pred=25,away_pred=20) for i in range(500)]
        test=dict(game_id="test",season=2006,prob_elo=.55,prob_home=.75,
                  outcome_home=0.,home_pred=25,away_pred=20)
        a,w=reconstruct_history(history+[test])
        b,w2=reconstruct_history(history+[dict(test,outcome_home=1.)])
        self.assertEqual(w,w2)
        self.assertEqual(a[-1]["prob_home"],b[-1]["prob_home"])
        self.assertEqual(w["2005"],.5)
        self.assertEqual(w["2006"],1.)

    def test_scope_and_pending(self):
        pending=settled(status="pending")
        del pending["home_score"],pending["away_score"]
        r=compare([archived()],[pending])[0]
        self.assertNotIn("outcome_home",r)
        self.assertEqual(score([r],.5,"threshold")["finished"],0)

if __name__=="__main__":
    unittest.main()
