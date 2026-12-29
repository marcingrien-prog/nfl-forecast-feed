import unittest
from nfl_forecast.studio import season_data


def row(week, home, away, score="6"):
    return dict(game_id=f"2025_{week:02d}_{away}_{home}", home_team=home, away_team=away,
                season="2025", week=str(week), game_type="REG",location="Home",stadium="",
                roof="", home_rest="7",away_rest="7",home_score=score,away_score="3",overtime="0")


class StudioTest(unittest.TestCase):
    def test_strict_cutoff(self):
        def generate(score):
            games=[row(1,"CIN","BAL",score),row(1,"PIT","CLE"),row(2,"BAL","CLE")]
            return season_data(games)[1]
        a,b=generate("0"),generate("35")
        self.assertEqual(a["2025_01_BAL_CIN"],b["2025_01_BAL_CIN"])
        self.assertEqual(a["2025_01_CLE_PIT"],b["2025_01_CLE_PIT"])
        self.assertNotEqual(a["2025_02_CLE_BAL"],b["2025_02_CLE_BAL"])

    def test_open_fixture_excluded(self):
        past,profiles,_=season_data([row(1,"PIT","CLE","")])
        self.assertEqual(len(past),0)
        self.assertEqual(len(profiles),1)

    def test_weather_only_for_matching_hour(self):
        from datetime import datetime, timedelta, timezone
        from nfl_forecast.studio import at_kickoff
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        hourly=dict(time=[int(now.timestamp()+3600)],temperature_2m=[1],wind_speed_10m=[10],
                    precipitation_probability=[50],weather_code=[3])
        self.assertIsNone(at_kickoff(hourly,now,now))
        self.assertIsNone(at_kickoff(hourly,now+timedelta(days=1),now))
        self.assertEqual(at_kickoff(hourly,now+timedelta(minutes=75),now)["wind"],10)

    def test_pair_agreement(self):
        from nfl_forecast.studio import agreement
        k="2026_15_CIN_BAL"
        votes=dict(game_id=k,v1="CIN",v4="BAL",v5="BAL",v6="BAL",v7="BAL",v8="BAL",v12="BAL")
        summary=agreement({k:votes})
        self.assertEqual(summary["unanimous"],0)
        self.assertEqual(sum(summary["pairs"]),15)
