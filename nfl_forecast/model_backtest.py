"""Annual expanding-window logistic benchmark with weekly-safe fingerprints."""
import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .__main__ import ROOT, metrics
from .features import CONTEXTS

FEATURES = ("home_off_pass_rate", "home_off_success_rate", "away_def_pass_faced_rate", "away_def_success_allowed_rate", "away_off_pass_rate", "away_off_success_rate", "home_def_pass_faced_rate", "home_def_success_allowed_rate")
COUNTS = ("home_off_plays", "away_def_plays", "away_off_plays", "home_def_plays")


def load_rows(path):
    grouped = defaultdict(dict)
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            grouped[row["game_id"]][row["context"]] = row
    return grouped


def vector(group, elo_p):
    values = [math.log(elo_p / (1 - elo_p))]
    for context in CONTEXTS:
        row = group[context]
        values.extend(float(row[key]) if row[key] else 0.0 for key in FEATURES)
        values.extend(math.log1p(int(row[key])) for key in COUNTS)
    return values


def run(start, end):
    features = load_rows(ROOT / "data" / "features" / f"situations-1999-{end}.csv")
    sha = sorted((ROOT / "data" / "runs").glob(f"*-1999-{end}"))[-1]
    elo_file = sha / "predictions.csv"
    elo = {}
    with elo_file.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            elo[row["game_id"]] = row
    missing = set(elo) - set(features)
    if missing:
        raise ValueError(f"Missing feature games: {len(missing)}")
    data = []
    for game_id, row in elo.items():
        p = float(row["prob_home"])
        data.append({"game_id": game_id, "season": int(row["season"]), "week": int(row["week"]), "prob_elo": p, "outcome_home": float(row["outcome_home"]), "vector": vector(features[game_id], p)})
    data.sort(key=lambda r: (r["season"], r["week"], r["game_id"]))
    predictions = []
    for season in range(start, end + 1):
        train = [r for r in data if r["season"] < season and r["outcome_home"] in (0.0, 1.0)]
        test = [r for r in data if r["season"] == season]
        if not test:
            continue
        if len(train) < 500:
            raise ValueError(f"Insufficient earlier games for {season}: {len(train)}")
        model = make_pipeline(StandardScaler(), LogisticRegression(alpha=10, max_iter=500))
        model.fit(np.array([r["vector"] for r in train]), np.array([int(r["outcome_home"]) for r in train]))
        probabilities = model.predict_proba(np.array([r["vector"] for r in test]))[:, 1]
        for game, probability in zip(test, probabilities):
            predictions.append({"game_id": game["game_id"], "season": season, "week": game["week"], "training_games": len(train), "prob_home": float(probability), "prob_elo": game["prob_elo"], "outcome_home": game["outcome_home"]})
        print(f"{season}: trained on {len(train)}, forecast {len(test)}", flush=True)
    by_season = defaultdict(list)
    for row in predictions:
        by_season[row["season"]].append(row)
    elo_rows = [{"prob_home": r["prob_elo"], "outcome_home": r["outcome_home"]} for r in predictions]
    report = {"method": "LogisticRegression C=0.1 + StandardScaler, trained once before each season on all earlier REG games excluding ties; Elo logit plus weekly situation fingerprints; no calibration or hyperparameter tuning", "range": [start, end], "games": len(predictions), "model": metrics(predictions), "elo_same_games": metrics(elo_rows), "by_season": {str(s): {"model": metrics(rows), "elo": metrics([{"prob_home": r["prob_elo"], "outcome_home": r["outcome_home"]} for r in rows])} for s, rows in sorted(by_season.items())}}
    folder = ROOT / "data" / "runs" / f"situational-logistic-{start}-{end}"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "predictions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(predictions[0]))
        writer.writeheader()
        writer.writerows(predictions)
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"model": report["model"], "elo": report["elo_same_games"]}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-season", type=int, default=2005)
    parser.add_argument("--through-season", type=int, default=2025)
    args = parser.parse_args()
    run(args.from_season, args.through_season)


if __name__ == "__main__":
    main()
