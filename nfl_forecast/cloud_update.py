"""Rebuild the next-week JSON on a free scheduled public GitHub runner."""
import csv
import json
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone

from .__main__ import ROOT, RAW, fetch
from .kickoff import is_upcoming, kickoff_utc


def command(*args):
    subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)


def main():
    fetch()
    source = sorted(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)[-1]
    with source.open(encoding="utf-8-sig", newline="") as handle:
        schedule = list(csv.DictReader(handle))
    manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8-sig"))
    snapshot = datetime.fromisoformat(manifest["retrieved_utc"])
    known_teams = defaultdict(set)
    for row in schedule:
        if row["game_type"] == "REG" and row["home_score"] and row["away_score"]:
            known_teams[int(row["season"])].update((row["home_team"], row["away_team"]))
    upcoming = [r for r in schedule
                if r["game_type"] in {"REG", "WC", "DIV", "CON", "SB"}
                and is_upcoming(r, snapshot)
                and (r["game_type"] == "REG" or
                     (r["home_team"] in known_teams[int(r["season"])]
                      and r["away_team"] in known_teams[int(r["season"])]))]
    public = ROOT / "public"
    public.mkdir(exist_ok=True)
    forecast_type = None
    pending = []
    missing_plays = []
    if upcoming:
        season, week = min((int(r["season"]), int(r["week"])) for r in upcoming)
        forecast_type = next(r["game_type"] for r in upcoming if (int(r["season"]), int(r["week"])) == (season, week))
        # Revisit a rollover later today if the source has not settled the last round.
        pending = [r["game_id"] for r in schedule
                   if int(r["season"]) == season and int(r["week"]) == week - 1
                   and r["game_type"] in {"REG", "WC", "DIV", "CON", "SB"}
                   and not (r["home_score"] and r["away_score"]) and kickoff_utc(r)]
        if season < 2006:
            raise ValueError("Need at least six prior seasons for model")
        end = season - 1
        command("nfl_forecast.data_archive", "--through-season", str(season), "--tags", "pbp")
        command("nfl_forecast.features", "--from-season", "1999", "--through-season", str(end))
        command("nfl_forecast", "backtest", "--from-season", "1999", "--through-season", str(end))
        command("nfl_forecast.score_backtest", "--through-season", str(end))
        if forecast_type == "REG":
            command("nfl_forecast.elo_tuned", "--through-season", str(end))
            command("nfl_forecast.tuned_model_backtest", "--through-season", str(end))
        command("nfl_forecast.forecast_next" if forecast_type == "REG" else "nfl_forecast.forecast_postseason")
        command("nfl_forecast.export_android")
        exported = ROOT / "data" / "forecasts" / f"import-{season}-{week}.json"
        payload = json.loads(exported.read_text(encoding="utf-8"))
        if forecast_type == "REG":
            try:
                from .pregame import prepare_scenarios
                prepare_scenarios(payload, source, ROOT)
            except Exception:
                import traceback
                traceback.print_exc()
                print("Skipping optional QB scenarios")
        if forecast_type == "REG":
            try:
                from .seven import attach
                attach(payload)
            except (ValueError, KeyError, TypeError, OSError):
                print("Skipping invalid optional SPLOT ballots")
        missing_plays = sorted({game_id for game in payload["games"] for game_id in
                                game.get("preweek_context", {}).get("pending_play_by_play", [])})
        if pending or missing_plays:
            payload["provisional"] = {"pending_previous_results": pending,
                                      "pending_play_by_play": missing_plays}
        (public / "forecast.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    status = {"checked_utc": datetime.now(timezone.utc).isoformat(), "source_file": source.name,
              "upcoming_games_with_known_teams": len(upcoming), "forecast_game_type": forecast_type,
              "pending_previous_results": pending, "pending_play_by_play": missing_plays,
              "forecast_published": bool(upcoming)}
    (public / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    print(json.dumps(status, indent=2))


if __name__ == "__main__":
    main()

