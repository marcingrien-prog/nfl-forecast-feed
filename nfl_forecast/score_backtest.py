"""Chronological point forecasts with prequential uncertainty estimates."""
import csv
import argparse
import json
import math
from collections import defaultdict

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .__main__ import ROOT
from .model_backtest import load_rows, vector


def crps_normal(mu, sigma, observed):
    z = (observed - mu) / sigma
    phi = math.exp(-z * z / 2) / math.sqrt(2 * math.pi)
    cdf = (1 + math.erf(z / math.sqrt(2))) / 2
    return sigma * (z * (2 * cdf - 1) + 2 * phi - 1 / math.sqrt(math.pi))


def summary(rows):
    if not rows:
        return None
    errors = [abs(float(r[side + "_pred"]) - float(r[side + "_score"])) for r in rows for side in ("home", "away")]
    crps = [crps_normal(float(r[side + "_pred"]), float(r[side + "_sigma"]), float(r[side + "_score"])) for r in rows for side in ("home", "away")]
    covered = [abs(float(r[side + "_pred"]) - float(r[side + "_score"])) <= 1.2815515655446004 * float(r[side + "_sigma"]) for r in rows for side in ("home", "away")]
    return {"games": len(rows), "score_mae": sum(errors) / len(errors), "score_crps": sum(crps) / len(crps), "score_80pct_coverage": sum(covered) / len(covered)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--through-season", type=int, default=2025)
    end = parser.parse_args().through_season
    feature_rows = load_rows(ROOT / "data" / "features" / f"situations-1999-{end}.csv")
    elo_file = sorted((ROOT / "data" / "runs").glob(f"*-1999-{end}"))[-1] / "predictions.csv"
    data = []
    with elo_file.open(encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            game = feature_rows[r["game_id"]]
            label = game["all"]
            data.append({"game_id": r["game_id"], "season": int(r["season"]), "week": int(r["week"]), "vector": vector(game, float(r["prob_home"])), "home_score": int(label["home_score"]), "away_score": int(label["away_score"])})
    output = []
    baseline = []
    residuals = [[], []]
    for season in range(2005, end + 1):
        train = [r for r in data if r["season"] < season]
        test = [r for r in data if r["season"] == season]
        if not test:
            continue
        model = make_pipeline(StandardScaler(), Ridge(alpha=100))
        model.fit(np.array([r["vector"] for r in train]), np.array([[r["home_score"], r["away_score"]] for r in train]))
        pred = model.predict(np.array([r["vector"] for r in test]))
        prior_means = [float(np.mean([r[f"{side}_score"] for r in train])) for side in ("home", "away")]
        sigma = [max(1.0, float(np.std(x, ddof=1))) if len(x) >= 200 else 14.0 for x in residuals]
        for r, pair in zip(test, pred):
            home, away = max(0.0, float(pair[0])), max(0.0, float(pair[1]))
            output.append({"game_id": r["game_id"], "season": season, "week": r["week"], "home_pred": home, "away_pred": away, "home_sigma": sigma[0], "away_sigma": sigma[1], "home_score": r["home_score"], "away_score": r["away_score"]})
            baseline.append({"home_pred": prior_means[0], "away_pred": prior_means[1], "home_sigma": sigma[0], "away_sigma": sigma[1], "home_score": r["home_score"], "away_score": r["away_score"]})
            residuals[0].append(home - r["home_score"])
            residuals[1].append(away - r["away_score"])
    by_season = defaultdict(list)
    for r in output:
        by_season[r["season"]].append(r)
    report = {"method": "Ridge alpha=100, annual expanding training; normal predictive score distributions with sigma from prior out-of-sample residuals (14-point fallback for first season); independent marginal score distributions", "overall": summary(output), "prior_mean_baseline": summary(baseline), "by_season": {str(s): summary(rows) for s, rows in sorted(by_season.items())}}
    folder = ROOT / "data" / "runs" / f"score-ridge-2005-{end}"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "predictions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"model": report["overall"], "prior_mean_baseline": report["prior_mean_baseline"]}, indent=2))


if __name__ == "__main__":
    main()
