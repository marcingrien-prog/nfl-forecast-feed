"""Annual out-of-sample situational forecasts using walk-selected Elo."""

import argparse
import csv
import json

import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .__main__ import ROOT, metrics
from .model_backtest import load_rows, vector


def run(end):
    features = load_rows(ROOT / "data" / "features" / f"situations-1999-{end}.csv")
    elo_runs = list((ROOT / "data" / "runs").glob(f"tuned-elo-*-1999-{end}"))
    if len(elo_runs) != 1:
        raise ValueError(f"Expected one tuned Elo run through {end}, found {len(elo_runs)}")
    with (elo_runs[0] / "predictions.csv").open(newline="", encoding="utf-8") as handle:
        elo = list(csv.DictReader(handle))
    data = []
    for row in elo:
        group = features[row["game_id"]]
        p = float(row["prob_home"])
        data.append({"game_id": row["game_id"], "season": int(row["season"]), "week": int(row["week"]),
                     "p_elo": p, "outcome_home": float(row["outcome_home"]), "x": vector(group, p),
                     "home_score": int(group["all"]["home_score"]), "away_score": int(group["all"]["away_score"])})
    predictions = []
    for season in range(2005, end + 1):
        train = [r for r in data if r["season"] < season]
        binary = [r for r in train if r["outcome_home"] in (0.0, 1.0)]
        test = [r for r in data if r["season"] == season]
        if not test:
            continue
        win_model = make_pipeline(StandardScaler(), LogisticRegression(alpha=10, max_iter=500))
        win_model.fit(np.array([r["x"] for r in binary]), np.array([int(r["outcome_home"]) for r in binary]))
        point_model = make_pipeline(StandardScaler(), Ridge(alpha=100))
        point_model.fit(np.array([r["x"] for r in train]), np.array([[r["home_score"], r["away_score"]] for r in train]))
        probabilities = win_model.predict_proba(np.array([r["x"] for r in test]))[:, 1]
        points = point_model.predict(np.array([r["x"] for r in test]))
        for r, p, pair in zip(test, probabilities, points):
            predictions.append({"game_id": r["game_id"], "season": season, "week": r["week"],
                                "prob_home": float(p), "prob_elo": r["p_elo"], "outcome_home": r["outcome_home"],
                                "home_pred": max(0.0, float(pair[0])), "away_pred": max(0.0, float(pair[1])),
                                "home_score": r["home_score"], "away_score": r["away_score"]})
    folder = ROOT / "data" / "runs" / f"tuned-situational-2005-{end}"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "predictions.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(predictions[0]))
        writer.writeheader()
        writer.writerows(predictions)
    report = {"games": len(predictions), "model": metrics(predictions),
              "tuned_elo": metrics([{"prob_home": r["prob_elo"], "outcome_home": r["outcome_home"]} for r in predictions])}
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"run": str(folder), **report}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--through-season", type=int, required=True)
    run(parser.parse_args().through_season)


if __name__ == "__main__":
    main()

