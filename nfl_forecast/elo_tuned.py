"""Chronologically select Elo parameters using completed prior REG seasons."""

import argparse
import csv
import hashlib
import itertools
import json
import math
from collections import defaultdict
from pathlib import Path

from .__main__ import ROOT, RAW, metrics

BASELINE = (65, 20, 1 / 3, False)
GRID = tuple(itertools.product((25, 50, 65, 80, 100), (10, 20, 30, 40, 50),
                               (0.0, 0.2, 1 / 3, 0.5, 0.67), (False, True)))


def load_regular(source, end):
    with source.open(newline="", encoding="utf-8-sig") as handle:
        games = [r for r in csv.DictReader(handle) if r["game_type"] == "REG"
                 and r["home_score"] and r["away_score"] and int(r["season"]) <= end]
    games.sort(key=lambda r: (int(r["season"]), int(r["week"]), r["game_id"]))
    for game in games:
        game["season"] = int(game["season"])
        game["week"] = int(game["week"])
        game["margin"] = int(game["home_score"]) - int(game["away_score"])
        game["outcome"] = 1.0 if game["margin"] > 0 else 0.0 if game["margin"] < 0 else 0.5
    return games


def probability(ratings, game, home_advantage, neutral_correction=True):
    advantage = 0 if neutral_correction and game["location"] == "Neutral" else home_advantage
    return 1 / (1 + 10 ** (-(ratings[game["home_team"]] + advantage - ratings[game["away_team"]]) / 400))


def update_size(game, k, use_margin):
    if not use_margin or game["margin"] == 0:
        return k
    return k * math.log1p(abs(game["margin"])) / math.log(8)


def simulate(games, params, neutral_correction=True):
    home_advantage, k, reversion, use_margin = params
    weeks = defaultdict(list)
    for i, game in enumerate(games):
        weeks[(game["season"], game["week"])].append(i)
    ratings = defaultdict(lambda: 1500.0)
    probs = [0.0] * len(games)
    previous_season = None
    for (season, _), indices in sorted(weeks.items()):
        if previous_season is not None and season != previous_season:
            for club in ratings:
                ratings[club] = 1500 + (ratings[club] - 1500) * (1 - reversion)
        previous_season = season
        pending = []
        for i in indices:
            game = games[i]
            p = probability(ratings, game, home_advantage, neutral_correction)
            probs[i] = p
            pending.append((game["home_team"], game["away_team"], update_size(game, k, use_margin) * (game["outcome"] - p)))
        for home, away, delta in pending:
            ratings[home] += delta
            ratings[away] -= delta
    return probs


def ratings_before(schedule, season, week, params):
    """Replay REG results before the target week using the selected parameters."""
    home_advantage, k, reversion, use_margin = params
    weeks = defaultdict(list)
    for row in schedule:
        key = (int(row["season"]), int(row["week"]))
        if row["game_type"] == "REG" and row["home_score"] and row["away_score"] and key < (season, week):
            game = dict(row)
            game["margin"] = int(game["home_score"]) - int(game["away_score"])
            game["outcome"] = 1.0 if game["margin"] > 0 else 0.0 if game["margin"] < 0 else 0.5
            weeks[key].append(game)
    ratings = defaultdict(lambda: 1500.0)
    previous_season = None
    for (s, _), batch in sorted(weeks.items()):
        if previous_season is not None and s != previous_season:
            for club in ratings:
                ratings[club] = 1500 + (ratings[club] - 1500) * (1 - reversion)
        previous_season = s
        pending = []
        for game in batch:
            p = probability(ratings, game, home_advantage)
            pending.append((game["home_team"], game["away_team"], update_size(game, k, use_margin) * (game["outcome"] - p)))
        for home, away, delta in pending:
            ratings[home] += delta
            ratings[away] -= delta
    if previous_season != season:
        for club in ratings:
            ratings[club] = 1500 + (ratings[club] - 1500) * (1 - reversion)
    return ratings


def run(source, end):
    games = load_regular(source, end)
    if end < 2005 or not games:
        raise ValueError("Need completed REG games through at least 2005")
    by_season = defaultdict(list)
    for i, game in enumerate(games):
        by_season[game["season"]].append(i)
    candidate_probs = {params: simulate(games, params) for params in GRID}
    loss_by_season = {
        params: {season: sum((probs[i] - games[i]["outcome"]) ** 2 for i in ids) for season, ids in by_season.items()}
        for params, probs in candidate_probs.items()
    }
    baseline = simulate(games, BASELINE, neutral_correction=False)
    walk = baseline.copy()
    selections = {}
    for season in range(2005, end + 1):
        selected = min(GRID, key=lambda params: sum(loss_by_season[params][s] for s in by_season if s < season))
        selections[season] = selected
        for i in by_season[season]:
            walk[i] = candidate_probs[selected][i]
    next_params = min(GRID, key=lambda params: sum(loss_by_season[params].values()))
    rows = [{"game_id": game["game_id"], "season": game["season"], "week": game["week"],
             "prob_home": walk[i], "outcome_home": game["outcome"]} for i, game in enumerate(games)]
    test = [r for r in rows if r["season"] >= 2005]
    run_path = ROOT / "data" / "runs" / f"tuned-elo-{hashlib.sha256(source.read_bytes()).hexdigest()[:16]}-1999-{end}"
    run_path.mkdir(parents=True, exist_ok=True)
    with (run_path / "predictions.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {
        "method": "Annual Brier selection among 250 Elo candidates using only earlier REG seasons; neutral-site advantage 0; weekly batch updates",
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "range": [1999, end],
        "grid_size": len(GRID), "baseline": metrics([{"prob_home": baseline[i], "outcome_home": games[i]["outcome"]} for i in range(len(games)) if games[i]["season"] >= 2005]),
        "walk": metrics(test), "next_season_params": list(next_params),
        "selections": {str(s): list(p) for s, p in selections.items()},
    }
    (run_path / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"run": str(run_path), "walk": report["walk"], "next_season_params": report["next_season_params"]}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    parser.add_argument("--through-season", type=int, default=2025)
    args = parser.parse_args()
    source = args.source or max(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)
    run(source, args.through_season)


if __name__ == "__main__":
    main()

