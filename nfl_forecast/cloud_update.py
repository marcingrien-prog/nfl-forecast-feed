"""Rebuild the next-week JSON on a free scheduled public GitHub runner."""
import csv
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from .__main__ import ROOT, RAW, fetch


def command(*args):
    subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)


def main():
    fetch()
    source = sorted(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)[-1]
    with source.open(encoding="utf-8-sig", newline="") as handle:
        upcoming = [r for r in csv.DictReader(handle) if r["game_type"] == "REG" and not r["home_score"] and not r["away_score"]]
    public = ROOT / "public"
    public.mkdir(exist_ok=True)
    if upcoming:
        season = min(int(r["season"]) for r in upcoming)
        if season < 2006:
            raise ValueError("Need at least six prior seasons for model")
        end = season - 1
        command("nfl_forecast.data_archive", "--through-season", str(season), "--tags", "pbp")
        command("nfl_forecast.features", "--from-season", "1999", "--through-season", str(end))
        command("nfl_forecast", "backtest", "--from-season", "1999", "--through-season", str(end))
        command("nfl_forecast.score_backtest", "--through-season", str(end))
        command("nfl_forecast.forecast_next")
        command("nfl_forecast.export_android")
        exported = ROOT / "data" / "forecasts" / f"import-{season}-{min(int(r['week']) for r in upcoming if int(r['season']) == season)}.json"
        shutil.copyfile(exported, public / "forecast.json")
    status = {"checked_utc": datetime.now(timezone.utc).isoformat(), "source_file": source.name, "upcoming_regular_season_games": len(upcoming), "forecast_published": upcoming != []}
    (public / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    print(json.dumps(status, indent=2))


if __name__ == "__main__":
    main()
