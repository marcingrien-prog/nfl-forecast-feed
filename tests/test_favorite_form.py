import copy
import unittest
from nfl_forecast.favorite_form import make_features, evaluate, fit_predict

def game(gid, week, date, home, away, hs, aws, hp=20., ap=20.):
    h={"game_id":gid,"season":2025,"week":week,"prob_elo":.6,"prob_home":.6,
       "outcome_home":1 if hs>aws else 0 if hs<aws else .5,
       "home_score":hs,"away_score":aws,"home_pred":hp,"away_pred":ap}
    s={"game_id":gid,"season":2025,"week":week,"gameday":date,"gametime":"13:00",
       "home_score":hs,"away_score":aws,"home_team":home,"away_team":away,"game_type":"REG"}
    return h,s

class FormTests(unittest.TestCase):
    def test_future_outcome_cannot_affect_current_feature(self):
        old=game("a",1,"2025-09-07","H","A",35,10)
        test=game("b",2,"2025-09-14","H","B",20,10)
        changed=game("b",2,"2025-09-14","H","B",5,40)
        a=make_features([old[0],test[0]],[old[1],test[1]])
        b=make_features([old[0],changed[0]],[old[1],changed[1]])
        self.assertEqual(a[1]["features"],b[1]["features"])
        self.assertEqual(a[1]["previous_games"],[1,0])
        self.assertTrue(a[1]["features"][1]>0 and a[1]["features"][2]>0)

    def test_same_week_never_enters_history(self):
        a,b=game("a",1,"2025-09-07","H","A",35,10),game("b",1,"2025-09-08","H","B",20,10)
        rows=make_features([a[0],b[0]],[a[1],b[1]])
        self.assertEqual([r["previous_games"] for r in rows],[[0,0],[0,0]])

    def test_delayed_game_excluded_by_cutoff(self):
        a,b=game("a",1,"2025-09-13","H","A",35,10),game("b",2,"2025-09-14","H","B",20,10)
        rows=make_features([a[0],b[0]],[a[1],b[1]])
        self.assertEqual(rows[1]["previous_games"],[0,0])

    def test_fit_does_not_read_test_outcome(self):
        train=[dict(prob_home=.6,outcome_home=float(i%2),features=[.4,i%3,i%4]) for i in range(100)]
        test=[dict(prob_home=.6,outcome_home=0,features=[.4,1,1])]
        other=[dict(test[0],outcome_home=1)]
        self.assertEqual(fit_predict(train,test,3),fit_predict(train,other,3))

    def test_score_paired_subsets(self):
        row={"prob_home":.8,"form":.6,"calibrated":.7,"outcome_home":1.}
        r=evaluate([row])
        self.assertEqual(r["same_baseline_subset"]["0.8"]["form"]["games"],1)
        self.assertEqual(r["own_threshold"]["0.8"]["form"]["games"],0)

if __name__=="__main__":
    unittest.main()
