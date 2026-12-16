"""Use opponent-adjusted drive efficiency to correct the REG win forecast."""

import csv
from collections import defaultdict
from itertools import groupby

import numpy as np
import polars as pl
from scipy.optimize import minimize
from scipy.special import expit, logit

from .__main__ import ROOT


MODEL_ID = "drive-efficiency-v1"
FRANCHISES = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
DRIVE_POINTS = {
    "Touchdown": 7,
    "Field goal": 3,
    "Opp touchdown": -7,
    "Safety": -2,
    "Punt": 0,
    "Turnover": 0,
    "Turnover on downs": 0,
    "End of half": 0,
    "Missed field goal": 0,
}


def _club(code):
    return FRANCHISES.get(code, code)


def _team_pair(game):
    return _club(game["home_team"]), _club(game["away_team"])


def _drive_rows(pbp, game_ids):
    """Keep the first eligible scrimmage play per drive from completed games."""
    drives = (
        pl.scan_parquet(pbp)
        .filter(
            (pl.col("season_type") == "REG")
            & pl.col("game_id").is_in(sorted(game_ids))
            & pl.col("fixed_drive").is_not_null()
            & pl.col("posteam").is_not_null()
            & pl.col("defteam").is_not_null()
            & pl.col("down").is_between(1, 4)
            & pl.col("yardline_100").is_not_null()
            & pl.col("half_seconds_remaining").is_not_null()
        )
        .select(
            "game_id", "posteam", "defteam", "play_id", "fixed_drive",
            "fixed_drive_result", "yardline_100", "half_seconds_remaining",
        )
        .sort("game_id", "play_id")
        .unique(subset=["game_id", "fixed_drive"], keep="first", maintain_order=True)
        .filter(pl.col("fixed_drive_result").is_in(list(DRIVE_POINTS)))
        .collect()
    )
    by_game = defaultdict(list)
    for drive in drives.iter_rows(named=True):
        by_game[drive["game_id"]].append(drive)
    return by_game


def _completed_schedule(source, cutoff):
    schedule = defaultdict(lambda: defaultdict(list))
    with source.open(newline="", encoding="utf-8-sig") as file:
        for game in csv.DictReader(file):
            if game["game_type"] != "REG" or not game["home_score"] or not game["away_score"]:
                continue
            season, week = int(game["season"]), int(game["week"])
            if (season, week) < cutoff:
                schedule[season][week].append(game)
    return schedule


class _DriveRatings:
    def __init__(self):
        self.offense = defaultdict(float)
        self.defense = defaultdict(float)
        self.expected = defaultdict(lambda: [12.0, 6])

    def begin_season(self):
        for ratings in (self.offense, self.defense):
            for team in ratings:
                ratings[team] *= 0.5
        for cell in self.expected.values():
            cell[0] = 12 + 0.5 * (cell[0] - 12)
            cell[1] = 6 + 0.5 * (cell[1] - 6)

    def features(self, game):
        home, away = _team_pair(game)
        return self.offense[home] - self.offense[away], self.defense[away] - self.defense[home]

    def update_week(self, games, drives):
        totals = defaultdict(lambda: [0.0, 0])
        context_totals = defaultdict(lambda: [0.0, 0])
        for game in games:
            clubs = set(_team_pair(game))
            for drive in drives[game["game_id"]]:
                a, b = _club(drive["posteam"]), _club(drive["defteam"])
                if {a, b} != clubs:
                    continue
                context = (min(9, int(drive["yardline_100"]) // 10),
                           drive["half_seconds_remaining"] < 120)
                total, count = self.expected[context]
                scored = DRIVE_POINTS[drive["fixed_drive_result"]]
                residual = scored - total / count - self.offense[a] - self.defense[b]
                for key in (("offense", a), ("defense", b)):
                    totals[key][0] += residual
                    totals[key][1] += 1
                context_totals[context][0] += scored
                context_totals[context][1] += 1
        for (side, team), (total, count) in totals.items():
            ratings = self.offense if side == "offense" else self.defense
            ratings[team] += 0.15 * total / (count + 4)
        for context, (total, count) in context_totals.items():
            self.expected[context][0] += total
            self.expected[context][1] += count


def _make_features(source, season, week):
    schedule = _completed_schedule(source, (season, week))
    ratings = _DriveRatings()
    historical = {}
    for year in sorted(set(schedule) | {season}):
        ratings.begin_season()
        batches = schedule.get(year, {})
        ids = {game["game_id"] for games in batches.values() for game in games}
        if not ids:
            continue
        pbp = ROOT / "data" / "archive" / "pbp" / f"play_by_play_{year}.parquet"
        drives = _drive_rows(pbp, ids)
        if not drives:
            raise ValueError(f"No recognized NFL drives in eligible {year} games")
        if year == max(schedule) and not any(
            game["game_id"] in drives for game in batches[max(batches)]
        ):
            raise ValueError(f"No play-by-play for the latest completed week: {year} W{max(batches)}")
        for number in sorted(batches):
            games = sorted(batches[number], key=lambda game: game["game_id"])
            for game in games:
                historical[game["game_id"]] = ratings.features(game)
            ratings.update_week(games, drives)
    return historical, ratings


def _correction(history, features):
    """Fit against each season's preseason blend, pooling past seasons only."""
    numerator = denominator = 0.0
    decisive_count = 0
    design, outcomes, bases = [], [], []
    for _, batch in groupby(sorted(history, key=lambda row: int(row["season"])),
                            key=lambda row: int(row["season"])):
        if decisive_count < 500:
            weight = 0.5
        else:
            weight = np.clip(numerator / denominator, 0, 1) if denominator else 0.0
        for row in batch:
            elo, situational, outcome = (
                float(row[key]) for key in ("prob_elo", "prob_home", "outcome_home")
            )
            delta = situational - elo
            design.append(features[row["game_id"]])
            outcomes.append(outcome)
            bases.append(elo + weight * delta)
            if outcome != 0.5:
                numerator += (outcome - elo) * delta
                denominator += delta ** 2
                decisive_count += 1

    if decisive_count < 500:
        raise ValueError("Drive correction requires at least 500 decided historical REG games")
    offset = logit(bases)
    design = np.array(design)
    outcomes = np.array(outcomes)

    def objective(beta):
        z = offset + design @ beta
        loss = np.sum(np.logaddexp(0, z) - outcomes * z) + 10 * (beta @ beta)
        gradient = design.T @ (expit(z) - outcomes) + 20 * beta
        return loss, gradient

    fit = minimize(objective, np.zeros(2), jac=True, method="BFGS")
    if not fit.success:
        raise RuntimeError(f"Drive correction fit failed: {fit.message}")
    return fit.x


def predict(source, season, week, games, history):
    """Return each upcoming game ID and its shadow home-win probability."""
    if not games:
        return {}
    past = [row for row in history if int(row["season"]) < season]
    historical, ratings = _make_features(source, season, week)
    beta = _correction(past, historical)
    design = np.array([ratings.features(game) for game in games])
    baseline = np.array([float(game["prob_home"]) for game in games])
    probabilities = expit(logit(baseline) + design @ beta)
    return {game["game_id"]: float(p) for game, p in zip(games, probabilities)}

