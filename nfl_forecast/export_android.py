"""Convert local forecast CSV to the offline Android import format."""
import csv
import json
from pathlib import Path

from .__main__ import ROOT


def main():
    forecasts = sorted((ROOT / "data" / "forecasts").glob("week-*.csv"), key=lambda p: p.stat().st_mtime)
    if not forecasts:
        raise ValueError("Run python -m nfl_forecast.forecast_next first")
    source = forecasts[-1]
    with source.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    games = []
    for r in rows:
        game = {"game_id": r["game_id"], "season": int(r["season"]), "week": int(r["week"]), "gameday": r["gameday"], "home_team": r["home_team"], "away_team": r["away_team"], "prob_home": float(r["prob_home"]), "home_points": float(r["home_points"]), "away_points": float(r["away_points"]), "home_points_80_low": float(r["home_points_80_low"]), "home_points_80_high": float(r["home_points_80_high"]), "away_points_80_low": float(r["away_points_80_low"]), "away_points_80_high": float(r["away_points_80_high"])}
        if r.get("game_type"):
            game["game_type"] = r["game_type"]
        if r.get("kickoff_utc"):
            game["kickoff_utc"] = r["kickoff_utc"]
        if r.get("prob_home_elo"):
            game["prob_home_elo"] = float(r["prob_home_elo"])
        if r.get("prob_home_situational"):
            game["prob_home_situational"] = float(r["prob_home_situational"])
        if r.get("blend_weight_situational"):
            game["blend_weight_situational"] = float(r["blend_weight_situational"])
        if r.get("preweek_context"):
            game["preweek_context"] = json.loads(r["preweek_context"])
        if r.get("analysis"):
            game["analysis"] = json.loads(r["analysis"])
        games.append(game)
    payload = {"schema_version": 2 if all("preweek_context" in game for game in games) else 1, "season": int(rows[0]["season"]), "week": int(rows[0]["week"]), "source_sha256": rows[0]["source_sha256"], "source_retrieved_utc": rows[0]["source_retrieved_utc"], "games": games}
    assets = ROOT / "android" / "app" / "src" / "main" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "initial_forecasts.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    export = ROOT / "data" / "forecasts" / f"import-{payload['season']}-{payload['week']}.json"
    export.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(export)


if __name__ == "__main__":
    main()

