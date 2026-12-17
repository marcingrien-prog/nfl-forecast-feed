"""Preweek QB scenarios from timestamped nflverse depth charts."""

from datetime import datetime
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

import polars as pl
from scipy.special import expit, logit

from . import shadow_qb
from .shadow_drives import _club

MODEL_ID = "qb-depth-chart-scenarios-v1"
SOURCE = "https://github.com/nflverse/nflverse-data/releases/download/depth_charts"
CHANGE_WEIGHTS = (.63, .29, .08)


def get_chart(root, season, *, download=False):
    if season < 2025:
        return None
    path = root / "data/archive/depth_charts" / f"depth_charts_{season}.parquet"
    if path.is_file() or not download:
        return path if path.is_file() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(f"{SOURCE}/{path.name}", headers={"User-Agent": "nfl-forecast-feed/1"})
    with urlopen(request, timeout=12) as response:
        payload = response.read(8 * 1024 * 1024 + 1)
    if len(payload) > 8 * 1024 * 1024 or not payload.startswith(b"PAR1") or not payload.endswith(b"PAR1"):
        raise ValueError("Invalid nflverse chart download")
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        file.write(payload)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _starters(path, cutoff):
    snapshots = (
        pl.read_parquet(path)
        .filter((pl.col("pos_abb") == "QB") & (pl.col("pos_rank") == 1) & pl.col("gsis_id").is_not_null())
        .select("team", "gsis_id", pl.col("dt").str.to_datetime(time_zone="UTC", strict=False).dt.epoch("s"))
        .filter(pl.col("dt") <= cutoff)
        .filter(pl.col("dt") == pl.col("dt").max().over("team"))
        .group_by("team").agg(pl.col("gsis_id").unique())
        .filter(pl.col("gsis_id").list.len() == 1)
        .select("team", pl.col("gsis_id").list.first())
    )
    return {_club(team): qb for team, qb in snapshots.iter_rows()}


def predict(root, source, season, week, games, history, *, now, download=False):
    path = get_chart(root, season, download=download)
    if path is None:
        return {}, {}
    batches = list(shadow_qb._week_batches(source, season, week, now))
    if not batches or batches[-1][0] != (season, week):
        return {}, {}
    cutoff = batches[-1][1]
    starters = _starters(path, cutoff)
    if not any(_club(g[side]) in starters for g in games for side in ("home_team", "away_team")):
        return {}, {}
    features, ratings = shadow_qb._features(root, source, season, week, now)
    beta = shadow_qb._fit(history, features) if ratings else None
    if beta is None:
        return {}, {}
    results = {}
    for g in games:
        sides = []
        changed, chart_sides = False, 0
        for side in ("home", "away"):
            club = _club(g[f"{side}_team"])
            previous = ratings.team_form[club][-1] if ratings.team_form[club] else None
            previous_effect, _ = ratings.effect(club)
            starter = starters.get(club)
            chart_sides += int(starter is not None)
            if starter and previous and starter != previous:
                changed = True
                effect, _ = ratings.effect(club, starter)
                sides.append(tuple(zip((effect, previous_effect, 0.0), CHANGE_WEIGHTS)))
            elif starter and not previous:
                effect, _ = ratings.effect(club, starter)
                sides.append(((effect, 1.0),))
            else:
                sides.append(((previous_effect, 1.0),))
        base = float(g["prob_home"])
        p = sum(float(expit(logit(base)+beta*(h-a)))*hw*aw
                for h, hw in sides[0] for a, aw in sides[1])
        results[g["game_id"]] = {"prob_home": min(1., max(0., p)), "chart_sides": chart_sides,
                                 "chart_change": changed}
    return results, {"model": MODEL_ID, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                     "cutoff_utc": datetime.fromtimestamp(cutoff, tz=now.tzinfo).isoformat()}

