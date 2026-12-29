"""Regression cases for archive order, immutable baselines and staggered playoff games."""
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nfl_forecast import performance as pf


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "games.csv"
        self.now = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)
        self.start = datetime(2027, 1, 2, 21, 30, tzinfo=timezone.utc)
        self.game = dict(game_id="2026_17_WAS_JAX", season=2026, week=17, game_type="REG",
                         away_team="WAS", home_team="JAX", kickoff_utc=self.start.isoformat(),
                         prob_home=.6, home_points=26., away_points=20.,
                         prob_home_elo=.61, prob_home_situational=.58)
        self.forecast = dict(season=2026, week=17, source_retrieved_utc=self.now.isoformat(),
                             games=[self.game])
        self.schedule()

    def schedule(self, scores=","):
        g = self.game
        self.source.write_text("game_id,season,week,game_type,gameday,gametime,home_team,away_team,home_score,away_score\n"
                               f"{g['game_id']},2026,{g['week']},{g['game_type']},2027-01-02,16:30,JAX,WAS,{scores}\n")
        self.forecast["source_sha256"] = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def run_update(self, at=None):
        return pf.update(self.root, self.source, self.forecast, now=at or self.now)

    def shadow(self):
        path = self.root / pf.shadow_archive.DIRECTORY / "forecasts.jsonl"
        path.parent.mkdir(parents=True)
        record = {k: self.game[k] for k in ("game_id", "season", "week", "home_team", "away_team")}
        record.update(source_sha256=self.forecast["source_sha256"], recorded_utc=self.now.isoformat(),
                      week_first_kickoff_utc=self.start.isoformat(),
                      baseline={k: self.game[k] for k in ("prob_home", "home_points", "away_points")})
        path.write_text(json.dumps(record) + "\n")

    def test_components_survive_shadow_first_and_repeated_update(self):
        self.shadow()
        result = self.run_update()
        self.assertEqual(self.run_update(), result)
        self.assertEqual(result["summary"]["games"], 1)
        self.assertEqual(result["games"][0]["components"]["elo"]["prob_home"], .61)
        self.game["prob_home_elo"] = .9
        self.assertEqual(self.run_update(), result)
        self.schedule("0,17")
        row = pf.update(self.root, self.source, now=self.start + timedelta(hours=5))["games"][0]
        self.assertEqual(row["status"], "miss")
        self.assertEqual(row["components"]["situational"]["status"], "miss")
        self.assertEqual(datetime.fromisoformat(row["kickoff_utc"]), self.start)

    def test_different_baseline_cannot_be_joined(self):
        self.shadow()
        self.game["home_points"] = 25.
        row = self.run_update()["games"][0]
        self.assertEqual(row["home_points"], 26)
        self.assertNotIn("components", row)

    def test_no_late_enrichment(self):
        self.shadow()
        self.assertNotIn("components", self.run_update(self.start)["games"][0])

    def test_forecast_alone_and_wrong_source(self):
        self.assertIn("components", self.run_update()["games"][0])
        self.forecast["source_sha256"] = "different"
        with self.assertRaises(ValueError):
            self.run_update()

    def test_postseason_freeze_and_settle_without_regular_or_shadow_entries(self):
        self.game.update(game_id="2026_19_WAS_JAX", week=19, game_type="WC")
        self.forecast["week"] = 19
        self.schedule()
        self.game["kickoff_utc"] = self.now.isoformat()
        self.assertFalse(self.run_update()["games"])
        self.game["kickoff_utc"] = self.start.isoformat()
        self.assertFalse(self.run_update(self.start)["games"])
        self.assertEqual(self.run_update()["phases"]["postseason"]["pending"], 1)
        self.game["prob_home"] = .35
        self.assertEqual(self.run_update()["games"][0]["prob_home"], .6)
        self.schedule("20,17")
        result = pf.update(self.root, self.source, now=self.start + timedelta(hours=6))
        self.assertEqual(result["phases"]["regular"]["games"], 0)
        self.assertEqual(result["phases"]["postseason"]["hit"], 1)

    def test_revised_kickoff_before_capture_disqualifies_entry(self):
        self.run_update()
        self.schedule("24,10")
        self.source.write_text(self.source.read_text().replace("2027-01-02", "2026-12-29"))
        report = pf.update(self.root, self.source, now=self.start)
        self.assertEqual(report["games"][0]["status"], "unmatched")
        self.assertEqual(report["summary"]["completed"], 0)

    def test_seed_cannot_replace_baseline_or_arrive_late(self):
        self.shadow()
        (self.root / pf.COMPONENT_SEED).write_text(json.dumps({
            "source_committed_utc": self.start.isoformat(), "source_sha256": self.forecast["source_sha256"],
            "source_commit": "late", "games": {self.game["game_id"]: dict(elo=.7, situational=.9, prob_home=.6)}}))
        report = pf.update(self.root, self.source, now=self.start)
        self.assertNotIn("components", report["games"][0])
