import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from nfl_forecast.freshness import refresh_due
from nfl_forecast.kickoff import is_upcoming


class RolloverTest(unittest.TestCase):
    now = datetime.fromisoformat("2026-12-22T01:15:00+00:00")

    def test_late_score_does_not_block_next_round(self):
        old = dict(gameday="2026-12-21", gametime="20:15", home_score="", away_score="")
        new = dict(gameday="2026-12-24", gametime="20:15", home_score="", away_score="")
        self.assertTrue(is_upcoming(old, self.now.replace(minute=14)))
        self.assertEqual([r for r in (old, new) if is_upcoming(r, self.now)], [new])
        self.assertFalse(is_upcoming(dict(new, home_score="0", away_score="7"), self.now))
        self.assertTrue(is_upcoming(dict(new, gametime=""), self.now))
        self.assertFalse(is_upcoming(dict(new, gametime="", gameday="2026-12-20"), self.now))

    def test_same_day_is_insufficient(self):
        with TemporaryDirectory() as folder:
            public = Path(folder)
            self.assertTrue(refresh_due(public, self.now))
            status = {"forecast_published": True}
            feed = {"source_retrieved_utc": "2026-12-22T00:05:00+00:00",
                    "games": [{"kickoff_utc": self.now.isoformat()}]}

            def due():
                (public / "forecast.json").write_text(json.dumps(feed))
                (public / "status.json").write_text(json.dumps(status))
                return refresh_due(public, self.now)

            self.assertTrue(due())
            feed["games"].append({"kickoff_utc": "2026-12-25T01:15:00+00:00"})
            self.assertFalse(due())
            status["pending_previous_results"] = ["2026_15_NE_KC"]
            self.assertTrue(due())
            status["pending_previous_results"] = []
            status["pending_play_by_play"] = ["2026_15_NE_KC"]
            self.assertTrue(due())
            status["pending_play_by_play"] = []
            self.assertFalse(due())
            feed["source_retrieved_utc"] = "2026-12-21T23:59:00+00:00"
            self.assertTrue(due())
            feed["games"] = []
            feed["source_retrieved_utc"] = self.now.isoformat()
            self.assertTrue(due())
