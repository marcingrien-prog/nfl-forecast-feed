"""Run prespecified comparisons for regular-season games with a favourite at or below 55%."""

from collections import defaultdict, deque

import numpy as np
import polars as pl
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.preprocessing import StandardScaler

from .shadow_archive import is_balanced
from .shadow_drives import _club
from .shadow_qb import RESULT_DELAY, _passing, _Quarterbacks, _week_batches

MODEL_ID = "balanced-v1"


class DataUnavailable(Exception):
    """The input archive does not support a complete balanced-game comparison."""


def _feature_vector(p, elo, situational, profile):
    sign = 1 if p >= 0.5 else -1
    return [abs(p - 0.5), sign * (elo - 0.5), sign * (situational - 0.5),
            float(sign == 1), *(sign * x for x in profile)]


def _game_profiles(path, game_ids):
    plays = pl.scan_parquet(path).filter(
        pl.col("game_id").is_in(sorted(game_ids)) & (pl.col("season_type") == "REG")
        & pl.col("qtr").is_between(1, 4) & pl.col("down").is_between(1, 4)
        & pl.col("posteam").is_not_null()
    )
    early = (
        plays.filter((pl.col("down") <= 2) & (pl.col("score_differential").abs() <= 8)
                     & (pl.col("half_seconds_remaining") > 120)
                     & pl.col("play_type").is_in(["run", "pass"]) & pl.col("epa").is_not_null())
        .group_by("game_id", "posteam").agg(pl.col("epa").clip(-5, 5).mean().alias("early"))
    )
    fields = (
        plays.filter(pl.col("fixed_drive").is_not_null() & pl.col("yardline_100").is_not_null())
        .group_by("game_id", "posteam", "fixed_drive").agg(pl.col("yardline_100").sort_by("play_id").first())
        .group_by("game_id", "posteam").agg((100-pl.col("yardline_100")).mean().alias("field"))
    )
    joined = early.join(fields, on=["game_id", "posteam"], how="full", coalesce=True).collect()
    return {(game, _club(team)): (epa, field) for game, team, epa, field in joined.iter_rows()}


def _profiles(root, source, target, now):
    profiles, pending = {}, []
    team_history = defaultdict(lambda: deque(maxlen=8))
    quarterbacks = _Quarterbacks()
    seasons = defaultdict(list)
    for batch in _week_batches(source, *target, now):
        seasons[batch[0][0]].append(batch)

    def smooth(club, column, default):
        samples = [v[column] for v in team_history[club] if v[column] is not None]
        return (sum(samples) + 4 * default) / (len(samples) + 4)

    def last_qb_signal(club):
        prior = quarterbacks.team_form[club]
        return quarterbacks.rate(prior[-1]) - sum(map(quarterbacks.rate, prior))/len(prior) if prior else 0.0

    for season, batches in seasons.items():
        path = root / "data/archive/pbp" / f"play_by_play_{season}.parquet"
        past = {game["game_id"] for key, _, games in batches if key < target for game in games}
        if past and not path.is_file():
            raise DataUnavailable(f"No play-by-play for {season}")
        observations = _game_profiles(path, past) if past else {}
        passing = _passing(path, past) if past else {}
        for key, cutoff, games in batches:
            ready = [entry for entry in pending if entry[0] <= cutoff]
            pending = [entry for entry in pending if entry[0] > cutoff]
            for _, game, h, a, h_stats, a_stats, qb_plays in sorted(ready, key=lambda entry: entry[0]):
                quarterbacks.update(game, qb_plays)
                if h_stats is not None and a_stats is not None:
                    team_history[h].append((*h_stats, *a_stats))
                    team_history[a].append((*a_stats, *h_stats))
            for game in games:
                gid = game["game_id"]
                h, a = (_club(game[f"{side}_team"]) for side in ("home", "away"))
                early = smooth(h, 0, 0) + smooth(a, 2, 0) - smooth(a, 0, 0) - smooth(h, 2, 0)
                field = smooth(h, 1, 28) + smooth(a, 3, 28) - smooth(a, 1, 28) - smooth(h, 3, 28)
                profiles[gid] = (early, field, last_qb_signal(h)-last_qb_signal(a))
                if key < target:
                    pending.append((game["kickoff"] + RESULT_DELAY, game, h, a,
                                    observations.get((gid, h)), observations.get((gid, a)),
                                    passing.get(gid, ())))
    return profiles


def _train(history, profiles):
    pooled = defaultdict(list)
    for row in history:
        pooled[int(row["season"])].append(row)
    samples, outcome, baseline, game_ids = [], [], [], []
    count = 0
    numerator = denominator = 0.0
    for season in sorted(pooled):
        weight = (np.clip(numerator / denominator, 0, 1) if denominator else 0.0) if count >= 500 else .5
        for row in sorted(pooled[season], key=lambda r: (int(r["week"]), r["game_id"])):
            elo, situational, truth = (float(row[k]) for k in ("prob_elo", "prob_home", "outcome_home"))
            delta = situational - elo
            p = elo + weight * delta
            gid = row["game_id"]
            if is_balanced(p) and gid in profiles:
                samples.append(_feature_vector(p, elo, situational, profiles[gid]))
                outcome.append(truth if p >= .5 else 1 - truth)
                baseline.append(.5 + abs(p - .5))
                game_ids.append(gid)
            if truth != .5:
                count += 1
                numerator += (truth - elo) * delta
                denominator += delta ** 2
    if len(samples) < 250:
        raise DataUnavailable("Fewer than 250 previous balanced games")
    return np.array(samples), np.array(outcome), np.array(baseline), game_ids


def _predict_pair(samples, outcome, baseline, features):
    scaler = StandardScaler().fit(samples)
    past, current = scaler.transform(samples), scaler.transform(features)
    design = np.column_stack([np.ones(len(past)), past[:, :4]])
    offset = logit(baseline)
    favourite = .5 + features[:, 0]

    def objective(beta):
        z = offset + design @ beta
        loss = np.sum(np.logaddexp(0, z)-outcome*z) + 35*(beta @ beta)
        return float(loss), design.T @ (expit(z)-outcome) + 70*beta

    fit = minimize(objective, np.zeros(design.shape[1]), jac=True, method="L-BFGS-B")
    if not fit.success:
        raise RuntimeError(f"Unable to fit balanced forecast: {fit.message}")
    calibrated = expit(logit(favourite) + np.column_stack([np.ones(len(current)), current[:, :4]]) @ fit.x)
    residual = outcome - baseline
    for vector, original, adjusted in zip(current, favourite, calibrated):
        distance = np.sum((past - vector)**2, axis=1)
        nearby = np.argsort(distance, kind="stable")[:80]
        scale = max(float(distance[nearby[-1]]), 1e-6)
        weights = np.exp(-2 * distance[nearby] / scale)
        delta = np.clip((weights @ residual[nearby]) / (40 + weights.sum()), -.06, .06)
        yield float(adjusted), float(original + delta), nearby[:5]


def predict(root, source, season, week, games, history, *, now):
    selected = [game for game in games if is_balanced(float(game["prob_home"]))]
    if not selected:
        return {}
    if any(int(r["season"]) >= season for r in history):
        raise ValueError("Balanced training forecasts must come from earlier seasons")
    profiles = _profiles(root, source, (season, week), now)
    if any(game["game_id"] not in profiles for game in selected):
        raise DataUnavailable("No pregame profiles for part of the balanced cohort")
    samples, truth, baseline, game_ids = _train(history, profiles)
    batch = []
    for game in selected:
        values = [float(game[k]) for k in ("prob_home", "prob_home_elo", "prob_home_situational")]
        batch.append(_feature_vector(*values, profiles[game["game_id"]]))
    estimates = _predict_pair(samples, truth, baseline, np.array(batch))
    output = {}
    for game, (simple, analogues, neighbours) in zip(selected, estimates):
        fav_home = float(game["prob_home"]) >= .5
        output[game["game_id"]] = {
            "models_only": simple if fav_home else 1-simple,
            "similar_games": analogues if fav_home else 1-analogues,
            "nearest_game_ids": [game_ids[i] for i in neighbours],
        }
    return output

