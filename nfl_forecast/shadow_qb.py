"""Use the last known starter's form to adjust the win probability in shadow mode."""

import csv
from collections import defaultdict, deque
from datetime import datetime
from itertools import groupby

import numpy as np
import polars as pl
from scipy.optimize import minimize_scalar
from scipy.special import expit, logit

from .shadow_archive import EASTERN
from .shadow_drives import _club

MODEL_ID = "qb-previous-starter-v1"
DAY_SECONDS = 86400
RESULT_DELAY = 12 * 3600


class _Quarterbacks:
    def __init__(self):
        self.form = defaultdict(lambda: deque(maxlen=16))
        self.team_form = defaultdict(lambda: deque(maxlen=6))

    def rate(self, qb):
        sample = self.form.get(qb, ())
        return sum(epa for epa, _ in sample) / (150 + sum(count for _, count in sample))

    def effect(self, team, starter=None):
        recent = self.team_form[team]
        if starter is None and recent:
            starter = recent[-1]
        if not starter or not recent or not self.form.get(starter):
            return 0.0, False
        return self.rate(starter) - sum(map(self.rate, recent)) / len(recent), True

    def update(self, game, plays):
        for qb, epa, count in plays:
            self.form[qb].append((epa, count))
        for side in ("home", "away"):
            qb = game.get(f"{side}_qb_id")
            if qb:
                self.team_form[_club(game[f"{side}_team"])].append(qb)


def _passing(path, game_ids):
    results = pl.scan_parquet(path).filter(
        (pl.col("season_type") == "REG")
        & pl.col("game_id").is_in(sorted(game_ids))
        & (pl.col("qb_dropback") == 1)
        & pl.col("passer_player_id").is_not_null()
        & pl.col("epa").is_not_null()
    ).group_by("game_id", "posteam", "passer_player_id").agg(
        pl.col("epa").clip(-5, 5).sum().alias("epa"), pl.len().alias("n")
    ).sort("game_id", "posteam", "passer_player_id").collect()
    by_game = defaultdict(list)
    for game_id, _, qb, epa, count in results.iter_rows():
        by_game[game_id].append((qb, epa, count))
    return by_game


def _week_batches(source, season, week, now):
    with source.open(newline="", encoding="utf-8-sig") as file:
        schedule = defaultdict(list)
        for game in csv.DictReader(file):
            if game["game_type"] != "REG":
                continue
            key = (int(game["season"]), int(game["week"]))
            if key > (season, week) or (key < (season, week) and
                                        not (game["home_score"] and game["away_score"])):
                continue
            try:
                game["kickoff"] = datetime.strptime(
                    f"{game['gameday']} {game['gametime']}", "%Y-%m-%d %H:%M"
                ).replace(tzinfo=EASTERN).timestamp()
            except ValueError:
                game["kickoff"] = None
            schedule[key].append(game)
    for key, games in sorted(schedule.items()):
        kickoff = [game["kickoff"] for game in games]
        if None in kickoff:
            continue
        cutoff = min(kickoff) - DAY_SECONDS
        if key == (season, week):
            cutoff = min(now.timestamp(), cutoff)
        yield key, cutoff, games


def _features(root, source, season, week, now):
    batches = list(_week_batches(source, season, week, now))
    features, pending = {}, []
    ratings = _Quarterbacks()
    for year, year_batches in groupby(batches, key=lambda batch: batch[0][0]):
        year_batches = list(year_batches)
        ids = {game["game_id"] for key, _, games in year_batches for game in games
               if key < (season, week)}
        path = root / "data/archive/pbp" / f"play_by_play_{year}.parquet"
        plays = _passing(path, ids) if ids and path.is_file() else {}
        for key, cutoff, games in year_batches:
            ready = sorted((entry for entry in pending if entry[0] <= cutoff), key=lambda entry: entry[0])
            pending = [entry for entry in pending if entry[0] > cutoff]
            for _, game, prior_plays in ready:
                ratings.update(game, prior_plays)
            if key == (season, week):
                return features, ratings
            for game in games:
                home_qb, away_qb = game.get("home_qb_id"), game.get("away_qb_id")
                if home_qb and away_qb:
                    home, _ = ratings.effect(_club(game["home_team"]), home_qb)
                    away, _ = ratings.effect(_club(game["away_team"]), away_qb)
                    features[game["game_id"]] = home - away
                available = plays.get(game["game_id"])
                if available:
                    pending.append((game["kickoff"] + RESULT_DELAY, game, available))
    return features, None


def _fit(history, features):
    numerator = denominator = 0.0
    decisive = 0
    inputs, expected, actual = [], [], []
    for _, rows in groupby(sorted(history, key=lambda row: int(row["season"])),
                           key=lambda row: int(row["season"])):
        weight = 0.5
        if decisive >= 500:
            weight = np.clip(numerator / denominator, 0, 1) if denominator else 0.0
        for row in rows:
            elo, situation, outcome = (float(row[name]) for name in (
                "prob_elo", "prob_home", "outcome_home"
            ))
            delta = situation - elo
            if row["game_id"] in features:
                inputs.append(features[row["game_id"]])
                expected.append(elo + weight * delta)
                actual.append(outcome)
            if outcome != 0.5:
                decisive += 1
                numerator += (outcome - elo) * delta
                denominator += delta ** 2
    if len(actual) < 500 or not any(inputs):
        return None

    offset = logit(np.clip(expected, 1e-8, 1 - 1e-8))
    inputs, actual = np.asarray(inputs), np.asarray(actual)

    def loss(beta):
        z = offset + beta * inputs
        return float(np.mean(np.logaddexp(0, z) - actual * z) + 1e-4 * beta**2)

    fit = minimize_scalar(loss, bounds=(0, 6), method="bounded")
    return float(fit.x) if fit.success else None


def predict(root, source, season, week, games, history, *, now):
    """Keep the original forecast if the research inputs do not cover the week."""
    features, ratings = _features(root, source, season, week, now)
    beta = _fit(history, features) if ratings and len(features) >= 500 else None
    if beta is None:
        return {}
    candidates = {}
    for game in games:
        home, home_rated = ratings.effect(_club(game["home_team"]))
        away, away_rated = ratings.effect(_club(game["away_team"]))
        baseline = float(game["prob_home"])
        p = baseline
        if home != away and 0 < baseline < 1:
            p = float(expit(logit(baseline) + beta * (home - away)))
        candidates[game["game_id"]] = {"prob_home": p, "rated_sides": int(home_rated) + int(away_rated)}
    return candidates

