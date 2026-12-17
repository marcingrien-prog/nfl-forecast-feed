"""Compare experimental forecasts alongside the published Android feed."""

import csv
import hashlib
import json
import os
from pathlib import Path

import polars as pl

from . import shadow_archive, shadow_balanced, shadow_drives, shadow_points, shadow_possessions, shadow_qb, shadow_qb_scenarios
from .__main__ import ROOT


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def run(root=ROOT, *, now=None):
    public = root / "public"
    status = json.loads((public / "status.json").read_text(encoding="utf-8"))
    source_name = status["source_file"]
    if Path(source_name).name != source_name:
        raise ValueError("Invalid schedule snapshot name")
    source = root / "data" / "raw" / source_name
    pbp_dir = root / "data" / "archive" / "pbp"
    _, _, recorded = shadow_archive._archive(root)
    actual_possessions = {}
    for season in sorted({row["season"] for row in recorded if "possessions" in row}):
        path = pbp_dir / f"play_by_play_{season}.parquet"
        if path.is_file():
            try:
                actual_possessions.update(shadow_possessions.actual_counts(path))
            except (OSError, pl.exceptions.PolarsError) as error:
                print(f"Shadow possessions: results unavailable for {season} ({type(error).__name__})")
    shadow_archive.refresh(root, source, actual_possessions=actual_possessions)
    if not status["forecast_published"] or status.get("forecast_game_type") != "REG":
        print("Shadow v1: no regular-season round in this run")
        return

    published = json.loads((public / "forecast.json").read_text(encoding="utf-8"))
    season, week = published["season"], published["week"]
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if published["source_sha256"] != digest:
        raise ValueError("Published forecast and schedule snapshot do not match")
    if not shadow_archive.eligible(root, source, season, week, now=now):
        print(f"Shadow v1: {season} week {week} already recorded or outside the preweek window")
        return

    games = read_rows(root / "data" / "forecasts" / f"week-{season}-{week}-{digest[:16]}.csv")
    history_path = root / "data" / "runs" / f"tuned-situational-2005-{season - 1}" / "predictions.csv"
    history = read_rows(history_path)
    if {r["game_id"] for r in games} != {r["game_id"] for r in published["games"]}:
        raise ValueError("Shadow predictions must use the exact set of published games")
    if any(int(r["season"]) >= season for r in history):
        raise ValueError("Shadow training forecasts must come from earlier seasons")

    points = shadow_points.predict(source, season, week, games, history)
    drives = shadow_drives.predict(source, season, week, games, history)
    try:
        qb = shadow_qb.predict(root, source, season, week, games, history,
                              now=shadow_archive._utc(now))
    except (OSError, pl.exceptions.PolarsError) as error:
        print(f"Shadow QB: data unavailable ({type(error).__name__})")
        qb = {}
    try:
        qb_scenarios, chart_metadata = shadow_qb_scenarios.predict(
            root, source, season, week, games, history, now=shadow_archive._utc(now),
            download=os.getenv("GITHUB_ACTIONS") == "true",
        ) if qb else ({}, {})
    except (OSError, ValueError, pl.exceptions.PolarsError) as error:
        print(f"Shadow QB scenarios: lineup data unavailable ({type(error).__name__})")
        qb_scenarios, chart_metadata = {}, {}
    try:
        possessions = shadow_possessions.predict(source, season, week, pbp_dir=pbp_dir)
    except (OSError, pl.exceptions.PolarsError, shadow_possessions.DataUnavailable) as error:
        print(f"Shadow possessions: data unavailable ({type(error).__name__})")
        possessions = {}
    try:
        balanced = shadow_balanced.predict(root, source, season, week, games, history,
                                          now=shadow_archive._utc(now))
    except (OSError, pl.exceptions.PolarsError, shadow_balanced.DataUnavailable) as error:
        print(f"Shadow balanced: data unavailable ({type(error).__name__})")
        balanced = {}
    manifest_path = root / "data" / "archive" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    provenance = {
        "code_commit": os.getenv("GITHUB_SHA"),
        "point_model": shadow_points.MODEL_ID,
        "win_model": shadow_drives.MODEL_ID,
        "schedule_sha256": digest,
        "schedule_retrieved_utc": published["source_retrieved_utc"],
        "pbp_sha256_by_file": {asset["name"]: asset["sha256"] for asset in manifest["assets"]
                               if asset["tag"] == "pbp" and asset.get("sha256")},
        "training_predictions_sha256": hashlib.sha256(history_path.read_bytes()).hexdigest(),
    }
    if qb:
        provenance["qb_model"] = shadow_qb.MODEL_ID
    if qb_scenarios:
        provenance["qb_chart"] = chart_metadata
    if possessions:
        provenance["possessions_model"] = shadow_possessions.MODEL_ID
    if balanced:
        provenance["balanced_model"] = shadow_balanced.MODEL_ID
    count = shadow_archive.record(root, source, season, week, games, points, drives,
                                  qb=qb, qb_scenarios=qb_scenarios, possessions=possessions, balanced=balanced,
                                  market_snapshot_utc=published.get("source_retrieved_utc"),
                                  now=now, provenance=provenance)
    print(f"Shadow v1: archived {count} games for {season} week {week}")


if __name__ == "__main__":
    run()

