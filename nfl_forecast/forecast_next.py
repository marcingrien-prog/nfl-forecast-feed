"""Forecast next unplayed regular-season week from a frozen local snapshot."""
import csv
import json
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
from .elo_tuned import probability, ratings_before
from .game_analysis import build as build_analysis
from .kickoff import is_upcoming, kickoff_utc


def blend_weight(end):
    """Fit the convex model/Elo blend using previous out-of-sample seasons."""
    path = ROOT / "data" / "runs" / f"tuned-situational-2005-{end}" / "predictions.csv"
    with path.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["outcome_home"] in ("0.0", "1.0")]
    if len(rows) < 500:
        return 0.5
    errors = [(float(r["outcome_home"]) - float(r["prob_elo"]),
               float(r["prob_home"]) - float(r["prob_elo"])) for r in rows]
    numerator = sum(error * delta for error, delta in errors)
    denominator = sum(delta * delta for _, delta in errors)
    return min(1.0, max(0.0, numerator / denominator)) if denominator else 0.0


def main():
    source = sorted(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)[-1]
    manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8-sig"))
    with source.open(encoding="utf-8-sig", newline="") as handle:
        schedule = [r for r in csv.DictReader(handle) if r["game_type"] == "REG"]
    snapshot = datetime.fromisoformat(manifest["retrieved_utc"])
    upcoming = [r for r in schedule if is_upcoming(r, snapshot)]
    if not upcoming:
        raise ValueError("No upcoming REG games in snapshot")
    season, week = min((int(r["season"]), int(r["week"])) for r in upcoming)
    target = [r for r in upcoming if (int(r["season"]), int(r["week"])) == (season, week)]
    completed = [g for g in load_games(source) if (g["season"], g["week"]) < (season, week)]
    elo_runs = list((ROOT / "data" / "runs").glob(f"tuned-elo-*-1999-{season - 1}"))
    if len(elo_runs) != 1:
        raise ValueError(f"Expected one tuned Elo run through {season - 1}, found {len(elo_runs)}")
    elo_run = elo_runs[0]
    params = json.loads((elo_run / "report.json").read_text(encoding="utf-8"))["next_season_params"]
    ratings = ratings_before(schedule, season, week, params)
    weight = blend_weight(season - 1)
    # Current-season play fingerprints are updated only through earlier weeks.
    prior = {g["game_id"] for g in completed if g["season"] == season}
    aggregates = game_plays(ROOT / "data" / "archive" / "pbp" / f"play_by_play_{season}.parquet", prior)
    # Restrict the diagnostic to prior games that ought to have play records.
    missing_plays = sorted(prior - {key[0] for key in aggregates})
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
    elo_file = elo_run / "predictions.csv"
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
    analyzed_at = datetime.now(timezone.utc)
    for g in target:
        p_elo = probability(ratings, g, params[0])
        x = np.array([vector(feature_rows[g["game_id"]], p_elo)])
        p_model = float(model.predict_proba(x)[0, 1])
        p = (1 - weight) * p_elo + weight * p_model
        points = np.maximum(0, point_model.predict(x)[0])
        analysis = build_analysis(ROOT, g, feature_rows[g["game_id"]], ratings, params[0],
                                  model, x, p_elo, p_model, p, weight, now=analyzed_at)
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
        if missing_plays:
            preweek["pending_play_by_play"] = missing_plays
        output.append({"game_id": g["game_id"], "season": season, "week": week, "gameday": g["gameday"], "home_team": g["home_team"], "away_team": g["away_team"], "prob_home": p, "prob_away": 1 - p, "prob_home_elo": p_elo, "prob_home_situational": p_model, "blend_weight_situational": weight, "home_points": float(points[0]), "away_points": float(points[1]), "home_points_80_low": max(0, float(points[0] - 1.2815515655446004 * sigmas[0])), "home_points_80_high": float(points[0] + 1.2815515655446004 * sigmas[0]), "away_points_80_low": max(0, float(points[1] - 1.2815515655446004 * sigmas[1])), "away_points_80_high": float(points[1] + 1.2815515655446004 * sigmas[1]), "preweek_context": json.dumps(preweek, separators=(",", ":")), "source_sha256": manifest["sha256"], "source_retrieved_utc": manifest["retrieved_utc"]})
        output[-1]["analysis"] = json.dumps(analysis, ensure_ascii=False, separators=(",", ":"))
        output[-1]["kickoff_utc"] = kickoff_utc(g)
    folder = ROOT / "data" / "forecasts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"week-{season}-{week}-{manifest['sha256'][:16]}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    print(json.dumps({"file": str(path), "games": len(output), "season": season, "week": week, "snapshot_utc": manifest["retrieved_utc"], "elo_params": params, "blend_weight_situational": weight}, indent=2))


if __name__ == "__main__":
    main()

