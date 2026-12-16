"""Forecast next unplayed regular-season week from a frozen local snapshot."""
import csv
import json
import math
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .__main__ import ROOT, RAW, load_games
from .features import CONTEXTS, game_plays, rate
from .model_backtest import load_rows, vector


def main():
    source = sorted(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)[-1]
    manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8-sig"))
    with source.open(encoding="utf-8-sig", newline="") as handle:
        schedule = [r for r in csv.DictReader(handle) if r["game_type"] == "REG"]
    upcoming = [r for r in schedule if not r["home_score"] and not r["away_score"]]
    if not upcoming:
        raise ValueError("No upcoming REG games in snapshot")
    season, week = min((int(r["season"]), int(r["week"])) for r in upcoming)
    target = [r for r in upcoming if (int(r["season"]), int(r["week"])) == (season, week)]
    completed = [g for g in load_games(source) if (g["season"], g["week"]) < (season, week)]
    ratings = defaultdict(lambda: 1500.0)
    by_week = defaultdict(list)
    for game in completed:
        by_week[(game["season"], game["week"])].append(game)
    previous_season = None
    for (s, w), batch in sorted(by_week.items()):
        if previous_season is not None and s != previous_season:
            for club in ratings:
                ratings[club] = 1500 + (ratings[club] - 1500) * (2 / 3)
        previous_season = s
        pending = []
        for g in batch:
            h, a = g["home_team"], g["away_team"]
            p = 1 / (1 + 10 ** (-(ratings[h] + 65 - ratings[a]) / 400))
            y = 1.0 if g["home_score"] > g["away_score"] else 0.0 if g["home_score"] < g["away_score"] else 0.5
            pending.append((h, a, 20 * (y - p)))
        for h, a, delta in pending:
            ratings[h] += delta
            ratings[a] -= delta
    if previous_season != season:
        for club in ratings:
            ratings[club] = 1500 + (ratings[club] - 1500) * (2 / 3)
    # Current-season play fingerprints are updated only through earlier weeks.
    prior = {g["game_id"] for g in completed if g["season"] == season}
    aggregates = game_plays(ROOT / "data" / "archive" / "pbp" / f"play_by_play_{season}.parquet", prior)
    team = defaultdict(lambda: [0, 0, 0])
    for (_, offense, defense, context), values in aggregates.items():
        for side, club in (("offense", offense), ("defense", defense)):
            dest = team[(club, side, context)]
            for i in range(3):
                dest[i] += values[i]
    feature_rows = {}
    for g in target:
        group = {}
        for context in CONTEXTS:
            ho = team[(g["home_team"], "offense", context)]
            ao = team[(g["away_team"], "offense", context)]
            hd = team[(g["home_team"], "defense", context)]
            ad = team[(g["away_team"], "defense", context)]
            group[context] = {"home_off_plays": ho[0], "home_off_pass_rate": rate(ho[1], ho[0]), "home_off_success_rate": rate(ho[2], ho[0]), "away_def_plays": ad[0], "away_def_pass_faced_rate": rate(ad[1], ad[0]), "away_def_success_allowed_rate": rate(ad[2], ad[0]), "away_off_plays": ao[0], "away_off_pass_rate": rate(ao[1], ao[0]), "away_off_success_rate": rate(ao[2], ao[0]), "home_def_plays": hd[0], "home_def_pass_faced_rate": rate(hd[1], hd[0]), "home_def_success_allowed_rate": rate(hd[2], hd[0])}
        feature_rows[g["game_id"]] = group
    historical = load_rows(ROOT / "data" / "features" / f"situations-1999-{season - 1}.csv")
    elo_file = sorted((ROOT / "data" / "runs").glob(f"*-1999-{season - 1}"))[-1] / "predictions.csv"
    train_x, train_y = [], []
    with elo_file.open(encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            if r["outcome_home"] not in ("0.0", "1.0"):
                continue
            train_x.append(vector(historical[r["game_id"]], float(r["prob_home"])))
            train_y.append(int(float(r["outcome_home"])))
    model = make_pipeline(StandardScaler(), LogisticRegression(alpha=10, max_iter=500))
    model.fit(np.array(train_x), np.array(train_y))
    point_model = make_pipeline(StandardScaler(), Ridge(alpha=100))
    point_x, point_y = [], []
    with elo_file.open(encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            game = historical[r["game_id"]]
            point_x.append(vector(game, float(r["prob_home"])))
            point_y.append([int(game["all"]["home_score"]), int(game["all"]["away_score"])])
    point_model.fit(np.array(point_x), np.array(point_y))
    with (ROOT / "data" / "runs" / f"score-ridge-2005-{season - 1}" / "predictions.csv").open(encoding="utf-8", newline="") as handle:
        previous = list(csv.DictReader(handle))
    sigmas = [max(1.0, float(np.std([float(r[f"{side}_pred"]) - float(r[f"{side}_score"]) for r in previous], ddof=1))) for side in ("home", "away")]
    output = []
    for g in target:
        p_elo = 1 / (1 + 10 ** (-(ratings[g["home_team"]] + 65 - ratings[g["away_team"]]) / 400))
        x = np.array([vector(feature_rows[g["game_id"]], p_elo)])
        p = float(model.predict_proba(x)[0, 1])
        points = np.maximum(0, point_model.predict(x)[0])
        def profile(club):
            offense = {}
            defense = {}
            for context in ("all", "early_down", "third_short", "third_long", "red_zone"):
                off = team[(club, "offense", context)]
                deff = team[(club, "defense", context)]
                offense[context] = {"plays": off[0], "pass_plays": off[1], "successful_plays": off[2]}
                defense[context] = {"plays_faced": deff[0], "pass_plays_faced": deff[1], "successful_plays_allowed": deff[2]}
            return {"offense": offense, "defense": defense}
        preweek = {"cutoff": f"before_{season}_week_{week}", "home": profile(g["home_team"]), "away": profile(g["away_team"])}
        output.append({"game_id": g["game_id"], "season": season, "week": week, "gameday": g["gameday"], "home_team": g["home_team"], "away_team": g["away_team"], "prob_home": p, "prob_away": 1 - p, "prob_home_elo": p_elo, "home_points": float(points[0]), "away_points": float(points[1]), "home_points_80_low": max(0, float(points[0] - 1.2815515655446004 * sigmas[0])), "home_points_80_high": float(points[0] + 1.2815515655446004 * sigmas[0]), "away_points_80_low": max(0, float(points[1] - 1.2815515655446004 * sigmas[1])), "away_points_80_high": float(points[1] + 1.2815515655446004 * sigmas[1]), "preweek_context": json.dumps(preweek, separators=(",", ":")), "source_sha256": manifest["sha256"], "source_retrieved_utc": manifest["retrieved_utc"]})
    folder = ROOT / "data" / "forecasts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"week-{season}-{week}-{manifest['sha256'][:16]}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    print(json.dumps({"file": str(path), "games": len(output), "season": season, "week": week, "snapshot_utc": manifest["retrieved_utc"]}, indent=2))


if __name__ == "__main__":
    main()

