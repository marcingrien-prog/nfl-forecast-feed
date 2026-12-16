"""Replay the shadow point model through the start of one regular-season week."""
import csv
from itertools import groupby
from pathlib import Path
from statistics import NormalDist

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


MODEL_ID = "points_two_speed_ridge_v1"
HALF_LIVES_WEEKS = (6, 18)
FIRST_RESIDUAL_SEASON = 2013
NORMAL_80 = NormalDist().inv_cdf(0.9)


def _week(row):
    return int(row["season"]), int(row["week"])


def _read_games(source, cutoff, target_ids):
    with source.open(newline="", encoding="utf-8-sig") as file:
        rows = [r for r in csv.DictReader(file) if r["game_type"] == "REG"]
    target = [r for r in rows if _week(r) == cutoff and r["game_id"] in target_ids]
    if len(target) != len(target_ids):
        raise ValueError(f"{MODEL_ID}: target games missing or duplicated in schedule")
    completed = [
        r for r in rows if _week(r) < cutoff and r["home_score"] and r["away_score"]
    ]
    return sorted(completed + target, key=lambda r: (*_week(r), r["game_id"]))


def _ratings(schedule, cutoff):
    team_ids = sorted({row[side] for row in schedule for side in ("home_team", "away_team")})
    team_index = {team: i for i, team in enumerate(team_ids)}
    n = len(team_index)
    penalty = np.eye(2 * n + 1)
    penalty[-1, -1] = 0.25
    states = [(np.zeros_like(penalty), np.zeros(len(penalty))) for _ in HALF_LIVES_WEEKS]
    previous_week = None
    ratings = {}
    for (season, week), rows in groupby(schedule, key=_week):
        batch = list(rows)
        design = np.zeros((2 * len(batch), len(penalty)))
        for i, row in enumerate(batch):
            home, away = team_index[row["home_team"]], team_index[row["away_team"]]
            design[2 * i, [home, n + away]] = 1
            design[2 * i + 1, [away, n + home]] = 1
            if row["location"] != "Neutral":
                design[2 * i:2 * i + 2, -1] = (1, -1)
        if (season, week) < cutoff:
            points = np.array([
                int(row[key]) for row in batch for key in ("home_score", "away_score")
            ])
            centered_points = np.clip(points - 22, -22, 30)
        else:
            centered_points = None
        estimates = []
        for half_life, (gram, response) in zip(HALF_LIVES_WEEKS, states):
            if previous_week is not None:
                # The research model treats each offseason as eleven weeks.
                elapsed = week - previous_week[1] if season == previous_week[0] else 11
                decay = 2 ** (-elapsed / half_life)
                gram *= decay
                response *= decay
            coefficients = np.linalg.solve(gram + 4 * penalty, response)
            estimates.append((design @ coefficients).reshape(-1, 2))
            if centered_points is not None:
                gram += design.T @ design
                response += design.T @ centered_points
        for i, row in enumerate(batch):
            ratings[row["game_id"]] = (*estimates[0][i], *estimates[1][i], float(row["location"] != "Neutral"))
        previous_week = season, week
    return ratings


def _fit(features, points):
    return make_pipeline(StandardScaler(), Ridge(alpha=100)).fit(features, points)


def _point_features(rows, ratings, keys):
    return np.array([
        (float(row[keys[0]]), float(row[keys[1]]), *ratings[row["game_id"]])
        for row in rows
    ])


def _residual_widths(features, points, years):
    residuals = []
    for year in np.unique(years[years >= FIRST_RESIDUAL_SEASON]):
        prior = years < year
        if not prior.any():
            continue
        test = years == year
        predictions = np.maximum(0, _fit(features[prior], points[prior]).predict(features[test]))
        residuals.append(points[test] - predictions)
    if not residuals or sum(map(len, residuals)) < 2:
        return None
    return NORMAL_80 * np.std(np.concatenate(residuals), axis=0, ddof=1)


def predict(source: Path, season: int, week: int, games: list[dict], history: list[dict]) -> dict:
    """Return scores and calibrated marginal 80% intervals keyed by game ID.

    The baseline history must be annual out-of-sample predictions. Historical
    ratings use only completed games from earlier weeks. The second-stage
    ridge and the interval calibration only use seasons earlier than season.
    """
    if not games:
        return {}
    ids = {game["game_id"] for game in games}
    if len(ids) != len(games):
        raise ValueError(f"{MODEL_ID}: duplicate target game IDs")
    schedule = _read_games(source, (season, week), ids)
    ratings = _ratings(schedule, (season, week))
    train = [row for row in history if int(row["season"]) < season]
    if not train:
        raise ValueError(f"{MODEL_ID}: no out-of-sample history from prior seasons")
    years = np.array([int(row["season"]) for row in train])
    train_features = _point_features(train, ratings, ("home_pred", "away_pred"))
    points = np.array([(float(row["home_score"]), float(row["away_score"])) for row in train])
    upcoming = _point_features(games, ratings, ("home_points", "away_points"))
    prediction = np.maximum(0, _fit(train_features, points).predict(upcoming))
    widths = _residual_widths(train_features, points, years)
    result = {}
    for i, game in enumerate(games):
        entry = {}
        for j, side in enumerate(("home", "away")):
            mean = float(prediction[i, j])
            entry[f"{side}_points"] = mean
            if widths is not None:
                entry[f"{side}_points_80_low"] = max(0.0, mean - float(widths[j]))
                entry[f"{side}_points_80_high"] = mean + float(widths[j])
        result[game["game_id"]] = entry
    return result

