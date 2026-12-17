"""Experimental forecast of combined regulation possessions."""

from collections import defaultdict, deque

import numpy as np
import polars as pl
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .__main__ import ROOT

MODEL_ID = "regulation-possessions-v1"
FRANCHISES = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
DAY = 86400
RESULT_DELAY = 12 * 3600


class DataUnavailable(Exception):
    """The data cannot support a complete possession forecast for this round."""


def _load_schedule(source, target):
    season, week = target
    requested = (pl.col("season") == season) & (pl.col("week") == week)
    prior = ((pl.col("season") < season) | ((pl.col("season") == season) & (pl.col("week") < week)))
    complete = pl.col("home_score").is_not_null() & pl.col("away_score").is_not_null()
    return (
        pl.read_csv(source, columns=["game_id", "season", "week", "home_team", "away_team",
                    "home_score", "away_score", "game_type", "gameday", "gametime"])
        .filter((pl.col("game_type") == "REG") & (requested | (prior & complete))
                & (pl.col("season") >= 2000))
        .with_columns((pl.col("gameday") + " " + pl.col("gametime"))
                      .str.strptime(pl.Datetime, "%Y-%m-%d %H:%M", strict=False)
                      .dt.replace_time_zone("America/New_York").dt.convert_time_zone("UTC")
                      .dt.epoch("s").alias("utc"))
        .sort("season", "week", "utc")
    )


def _valid_plays(path):
    return (
        pl.scan_parquet(path)
        .filter((pl.col("season_type") == "REG") & pl.col("qtr").is_between(1, 4)
                & pl.col("down").is_between(1, 4) & pl.col("fixed_drive").is_not_null()
                & pl.col("posteam").is_not_null())
    )


def _drive_counts(plays):
    return (plays.group_by("game_id", "posteam")
            .agg(pl.col("fixed_drive").n_unique().alias("possessions")))


def actual_counts(path):
    """Return regulation counts for final games with both offensive teams in the play log."""
    finals = (pl.scan_parquet(path).filter((pl.col("season_type") == "REG")
                                         & (pl.col("desc").str.strip_chars() == "END GAME"))
              .select("game_id").unique())
    counts = (
        _drive_counts(_valid_plays(path)).group_by("game_id")
        .agg(pl.len().alias("teams"), pl.col("possessions").sum())
        .filter(pl.col("teams") == 2).select("game_id", "possessions")
        .join(finals, on="game_id", how="semi").collect()
    )
    return dict(counts.iter_rows())


def _plays(path):
    valid_plays = _valid_plays(path)
    scrimmage = (
        valid_plays.filter(pl.col("play_type").is_in(["run", "pass"]))
        .select("game_id", "posteam", "fixed_drive", "qtr", "play_id",
                "quarter_seconds_remaining", "half_seconds_remaining", "score_differential")
        .sort("game_id", "play_id")
    )
    window = ["game_id", "posteam", "fixed_drive", "qtr"]
    scrimmage = scrimmage.with_columns(
        (pl.col("quarter_seconds_remaining").shift(1).over(window) -
         pl.col("quarter_seconds_remaining")).alias("seconds"),
        pl.col("score_differential").shift(1).over(window).alias("previous_score"),
    )
    neutral = ((pl.col("score_differential").abs() <= 8)
               & (pl.col("previous_score").abs() <= 8))
    trailing = ((pl.col("score_differential") < -8) & (pl.col("previous_score") < -8))
    ahead = ((pl.col("score_differential") > 8) & (pl.col("previous_score") > 8))
    pace = (
        scrimmage.filter(pl.col("seconds").is_between(12, 50)
                         & (pl.col("half_seconds_remaining") > 120))
        .group_by("game_id", "posteam")
        .agg(*[pl.col("seconds").filter(state).mean().alias(name)
               for name, state in (("neutral", neutral), ("trailing", trailing), ("ahead", ahead))])
    )
    drives = _drive_counts(valid_plays)
    summary = drives.join(pace, on=["game_id", "posteam"], how="left").collect()
    values = {}
    for row in summary.iter_rows(named=True):
        club = FRANCHISES.get(row["posteam"], row["posteam"])
        values[row["game_id"], club] = (
            row["possessions"], row["neutral"], row["trailing"], row["ahead"]
        )
    return values


def _pregame(schedule, pbp_dir, target):
    pending = []
    histories = defaultdict(lambda: deque(maxlen=12))
    records = []
    for (season,), slate in schedule.group_by("season", maintain_order=True):
        source = pbp_dir / f"play_by_play_{season}.parquet"
        observations = _plays(source) if source.is_file() else {}
        if not observations and season != target[0]:
            raise DataUnavailable(f"No regulation possessions available for season {season}")
        for (week,), batch in slate.group_by("week", maintain_order=True):
            if batch["utc"].null_count():
                raise DataUnavailable(f"No kickoff available in a {season} weekly batch")
            cutoff = batch["utc"].min() - DAY
            ready = [entry for entry in pending if entry[0] <= cutoff]
            pending = [entry for entry in pending if entry[0] > cutoff]
            for _, home, away, home_obs, away_obs in sorted(ready, key=lambda entry: entry[0]):
                observed_possessions = home_obs[0] + away_obs[0]
                histories[home].append((observed_possessions, *home_obs[1:]))
                histories[away].append((observed_possessions, *away_obs[1:]))
            for game in batch.iter_rows(named=True):
                home, away = (FRANCHISES.get(game[f"{side}_team"], game[f"{side}_team"])
                              for side in ("home", "away"))
                observed = [observations.get((game["game_id"], club)) for club in (home, away)]
                requested = (season, week) == target
                if not requested and any(obs is None for obs in observed):
                    continue
                features = []
                for club in (home, away):
                    for i, default in enumerate((22, 30, 27, 33)):
                        past = [v[i] for v in histories[club] if v[i] is not None]
                        features.append((sum(past) + 4 * default) / (len(past) + 4))
                records.append({"game_id": game["game_id"], "season": season, "week": week,
                                "actual_possessions": None if requested else observed[0][0] + observed[1][0],
                                **dict(zip(("h_poss", "h_neutral", "h_trail", "h_ahead",
                                            "a_poss", "a_neutral", "a_trail", "a_ahead"), features))})
                if not requested:
                    pending.append((game["utc"] + RESULT_DELAY, home, away, *observed))
    return pl.DataFrame(records)


def predict(source, season, week, *, pbp_dir=None):
    """Return a recent league prior and expected combined regulation possessions per target REG game."""
    target = season, week
    schedule = _load_schedule(source, target)
    if not schedule.filter((pl.col("season") == season) & (pl.col("week") == week)).height:
        return {}
    history = _pregame(schedule, pbp_dir or ROOT / "data/archive/pbp", target)
    in_sample = (history["season"] >= 2005) & (history["season"] < season)
    recent = in_sample & (history["season"] >= season - 2)
    upcoming = (history["season"] == season) & (history["week"] == week)
    if in_sample.sum() < 500 or recent.sum() < 100:
        raise DataUnavailable("Insufficient possession history")
    vectors = history.select(
        (pl.col("h_poss") + pl.col("a_poss")) / 2,
        (pl.col("h_neutral") + pl.col("a_neutral")) / 2,
        (pl.col("h_ahead") + pl.col("a_ahead") - pl.col("h_neutral") - pl.col("a_neutral")) / 2,
        (pl.col("h_trail") + pl.col("a_trail") - pl.col("h_neutral") - pl.col("a_neutral")) / 2,
    ).to_numpy()
    observed = history["actual_possessions"]
    baseline = float(observed.filter(recent).mean())
    model = make_pipeline(StandardScaler(), Ridge(alpha=100))
    model.fit(vectors[in_sample.to_numpy()], observed.filter(in_sample).to_numpy())
    estimates = model.predict(vectors[upcoming.to_numpy()])
    if not np.isfinite(estimates).all() or (estimates <= 0).any():
        raise ValueError("Invalid prediction for regulation possessions")
    return {game_id: {"baseline": baseline, "predicted": float(value)}
            for game_id, value in zip(history["game_id"].filter(upcoming), estimates)}



