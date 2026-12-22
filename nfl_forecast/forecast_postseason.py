"""Forecast the next postseason round from a pre-round schedule snapshot."""

import argparse
import csv
from datetime import datetime
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .__main__ import ROOT, RAW
from .kickoff import is_upcoming, kickoff_utc
from .features import CONTEXTS, game_plays, rate
from .model_backtest import load_rows, vector

POST = {"WC", "DIV", "CON", "SB"}


def completed(row):
    return row["home_score"] != "" and row["away_score"] != ""


def latest_features():
    paths = list((ROOT / "data" / "features").glob("situations-1999-*.csv"))
    return max(paths, key=lambda p: int(p.stem.rsplit("-", 1)[-1]))


def latest_elo():
    paths = [p for p in (ROOT / "data" / "runs").glob("*-1999-*") if (p / "predictions.csv").exists()]
    return max(paths, key=lambda p: int(p.name.rsplit("-", 1)[-1])) / "predictions.csv"


def latest_scores():
    paths = list((ROOT / "data" / "runs").glob("score-ridge-2005-*/predictions.csv"))
    return max(paths, key=lambda p: int(p.parent.name.rsplit("-", 1)[-1]))


def ratings_before(schedule, season, week):
    by_week = defaultdict(list)
    for row in schedule:
        key = (int(row["season"]), int(row["week"]))
        if row["game_type"] in POST | {"REG"} and completed(row) and key < (season, week):
            by_week[key].append(row)
    ratings = defaultdict(lambda: 1500.0)
    previous_season = None
    for (s, _), games in sorted(by_week.items()):
        if previous_season is not None and s != previous_season:
            for club in ratings:
                ratings[club] = 1500 + (ratings[club] - 1500) * (2 / 3)
        previous_season = s
        pending = []
        for game in games:
            home, away = game["home_team"], game["away_team"]
            advantage = 0 if game["location"] == "Neutral" else 65
            p = 1 / (1 + 10 ** (-(ratings[home] + advantage - ratings[away]) / 400))
            y = 1.0 if int(game["home_score"]) > int(game["away_score"]) else 0.0 if int(game["home_score"]) < int(game["away_score"]) else 0.5
            pending.append((home, away, 20 * (y - p)))
        for home, away, delta in pending:
            ratings[home] += delta
            ratings[away] -= delta
    if previous_season != season:
        for club in ratings:
            ratings[club] = 1500 + (ratings[club] - 1500) * (2 / 3)
    return ratings


def team_aggregates(season, schedule):
    completed_reg = {r["game_id"] for r in schedule if int(r["season"]) == season and r["game_type"] == "REG" and completed(r)}
    aggregates = game_plays(ROOT / "data" / "archive" / "pbp" / f"play_by_play_{season}.parquet", completed_reg)
    team = defaultdict(lambda: [0, 0, 0])
    for (_, offense, defense, context), values in aggregates.items():
        for side, club in (("offense", offense), ("defense", defense)):
            dest = team[(club, side, context)]
            for i in range(3):
                dest[i] += values[i]
    return team


def feature_group(game, team):
    group = {}
    for context in CONTEXTS:
        ho = team[(game["home_team"], "offense", context)]
        ao = team[(game["away_team"], "offense", context)]
        hd = team[(game["home_team"], "defense", context)]
        ad = team[(game["away_team"], "defense", context)]
        group[context] = {
            "home_off_plays": ho[0], "home_off_pass_rate": rate(ho[1], ho[0]), "home_off_success_rate": rate(ho[2], ho[0]),
            "away_def_plays": ad[0], "away_def_pass_faced_rate": rate(ad[1], ad[0]), "away_def_success_allowed_rate": rate(ad[2], ad[0]),
            "away_off_plays": ao[0], "away_off_pass_rate": rate(ao[1], ao[0]), "away_off_success_rate": rate(ao[2], ao[0]),
            "home_def_plays": hd[0], "home_def_pass_faced_rate": rate(hd[1], hd[0]), "home_def_success_allowed_rate": rate(hd[2], hd[0]),
        }
    return group


def profile(club, team):
    offense, defense = {}, {}
    for context in ("all", "early_down", "third_short", "third_long", "red_zone"):
        off = team[(club, "offense", context)]
        deff = team[(club, "defense", context)]
        offense[context] = {"plays": off[0], "pass_plays": off[1], "successful_plays": off[2]}
        defense[context] = {"plays_faced": deff[0], "pass_plays_faced": deff[1], "successful_plays_allowed": deff[2]}
    return {"offense": offense, "defense": defense}


def score_sigmas(season):
    with latest_scores().open(newline="", encoding="utf-8") as handle:
        previous = [r for r in csv.DictReader(handle) if int(r["season"]) < season]
    values = []
    for side in ("home", "away"):
        errors = [float(r[f"{side}_pred"]) - float(r[f"{side}_score"]) for r in previous]
        values.append(max(1.0, float(np.std(errors, ddof=1))) if len(errors) >= 200 else 14.0)
    return values


def run(source):
    manifest = json.loads(source.with_suffix(".json").read_text(encoding="utf-8-sig"))
    with source.open(newline="", encoding="utf-8-sig") as handle:
        schedule = list(csv.DictReader(handle))
    known_teams = defaultdict(set)
    for row in schedule:
        if row["game_type"] == "REG" and completed(row):
            known_teams[int(row["season"])].update((row["home_team"], row["away_team"]))
    snapshot = datetime.fromisoformat(manifest["retrieved_utc"])
    upcoming = [r for r in schedule if r["game_type"] in POST and is_upcoming(r, snapshot)
                and r["home_team"] in known_teams[int(r["season"])]
                and r["away_team"] in known_teams[int(r["season"])]]
    if not upcoming:
        raise ValueError("No named upcoming postseason games in snapshot")
    season, week = min((int(r["season"]), int(r["week"])) for r in upcoming)
    target = [r for r in upcoming if (int(r["season"]), int(r["week"])) == (season, week)]

    historical = load_rows(latest_features())
    train_x, train_scores = [], []
    with latest_elo().open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if int(row["season"]) >= season:
                continue
            game = historical[row["game_id"]]
            train_x.append(vector(game, float(row["prob_home"])))
            train_scores.append([int(game["all"]["home_score"]), int(game["all"]["away_score"])])
    if len(train_x) < 500:
        raise ValueError("Insufficient earlier REG games for postseason point model")
    point_model = make_pipeline(StandardScaler(), Ridge(alpha=100))
    point_model.fit(np.array(train_x), np.array(train_scores))
    sigmas = score_sigmas(season)
    ratings = ratings_before(schedule, season, week)
    team = team_aggregates(season, schedule)

    output = []
    for game in target:
        advantage = 0 if game["location"] == "Neutral" else 65
        p_elo = 1 / (1 + 10 ** (-(ratings[game["home_team"]] + advantage - ratings[game["away_team"]]) / 400))
        x = np.array([vector(feature_group(game, team), p_elo)])
        points = np.maximum(0, point_model.predict(x)[0])
        margin_sigma = math.hypot(*sigmas)
        p = (1 + math.erf((float(points[0]) - float(points[1])) / margin_sigma / math.sqrt(2))) / 2
        preweek = {"cutoff": f"after_{season}_regular_season_before_week_{week}", "home": profile(game["home_team"], team), "away": profile(game["away_team"], team)}
        output.append({
            "game_id": game["game_id"], "season": season, "week": week, "game_type": game["game_type"], "gameday": game["gameday"],
            "kickoff_utc": kickoff_utc(game),
            "home_team": game["home_team"], "away_team": game["away_team"], "prob_home": p, "prob_away": 1 - p,
            "prob_home_elo": p_elo, "home_points": float(points[0]), "away_points": float(points[1]),
            "home_points_80_low": max(0, float(points[0] - 1.2815515655446004 * sigmas[0])),
            "home_points_80_high": float(points[0] + 1.2815515655446004 * sigmas[0]),
            "away_points_80_low": max(0, float(points[1] - 1.2815515655446004 * sigmas[1])),
            "away_points_80_high": float(points[1] + 1.2815515655446004 * sigmas[1]),
            "preweek_context": json.dumps(preweek, separators=(",", ":")), "source_sha256": manifest["sha256"],
            "source_retrieved_utc": manifest["retrieved_utc"],
        })
    folder = ROOT / "data" / "forecasts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"week-{season}-{week}-{manifest['sha256'][:16]}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    print(json.dumps({"file": str(path), "games": len(output), "season": season, "week": week, "game_type": target[0]["game_type"]}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    source = args.source or max(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)
    run(source)


if __name__ == "__main__":
    main()

