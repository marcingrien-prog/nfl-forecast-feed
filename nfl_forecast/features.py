"""Leakage-safe weekly situation fingerprints from archived play-by-play."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

from .__main__ import ROOT, RAW, load_games

CONTEXTS = ("all", "early_down", "third_short", "third_long", "red_zone", "trailing", "late_game")
FIELDS = ("game_id", "season", "week", "season_type", "posteam", "defteam", "play_type", "down", "ydstogo", "yardline_100", "score_differential", "game_seconds_remaining", "yards_gained")


def game_plays(path, allowed):
    scan = pl.scan_parquet(path)
    missing = set(FIELDS) - set(scan.collect_schema().names())
    if missing:
        raise ValueError(f"{path.name}: missing {sorted(missing)}")
    frame = (scan.select(FIELDS)
             .filter((pl.col("season_type") == "REG") & pl.col("game_id").is_in(allowed)
                     & pl.col("play_type").is_in(["run", "pass"])
                     & pl.col("posteam").is_not_null() & pl.col("defteam").is_not_null()
                     & pl.col("down").is_between(1, 4) & pl.col("ydstogo").is_not_null()
                     & pl.col("yardline_100").is_not_null() & pl.col("yards_gained").is_not_null())
             .with_columns([
                 (pl.col("play_type") == "pass").cast(pl.Int8).alias("pass_play"),
                 (pl.col("yards_gained") >= pl.col("ydstogo") * pl.when(pl.col("down") == 1).then(0.4).when(pl.col("down") == 2).then(0.6).otherwise(1.0)).cast(pl.Int8).alias("success"),
             ]).collect())
    out = defaultdict(lambda: [0, 0, 0])
    for row in frame.iter_rows(named=True):
        down, distance, field = row["down"], row["ydstogo"], row["yardline_100"]
        contexts = ["all"]
        if down <= 2:
            contexts.append("early_down")
        if down == 3 and distance <= 3:
            contexts.append("third_short")
        if down == 3 and distance >= 8:
            contexts.append("third_long")
        if field <= 20:
            contexts.append("red_zone")
        if row["score_differential"] is not None and row["score_differential"] < 0:
            contexts.append("trailing")
        if row["game_seconds_remaining"] is not None and row["game_seconds_remaining"] <= 900:
            contexts.append("late_game")
        for context in contexts:
            values = out[(row["game_id"], row["posteam"], row["defteam"], context)]
            values[0] += 1
            values[1] += row["pass_play"]
            values[2] += row["success"]
    return out


def rate(numerator, denominator):
    return numerator / denominator if denominator else None


def build(from_season, through_season, source):
    games = [g for g in load_games(source) if g["season"] <= through_season]
    by_week = defaultdict(list)
    allowed = set()
    game_week = {}
    for g in games:
        by_week[(g["season"], g["week"])].append(g)
        allowed.add(g["game_id"])
        game_week[g["game_id"]] = g["week"]
    by_week_plays = defaultdict(list)
    archive = ROOT / "data" / "archive" / "pbp"
    if not archive.exists():
        raise ValueError("Missing PBP archive; run python -m nfl_forecast.data_archive")
    for season in sorted({g["season"] for g in games}):
        path = archive / f"play_by_play_{season}.parquet"
        if not path.exists():
            raise ValueError(f"Missing {path.name}")
        aggregates = game_plays(path, allowed)
        for (game_id, offense, defense, context), values in aggregates.items():
            by_week_plays[(season, game_week[game_id])].append((offense, defense, context, values))
    # Keep one fingerprint per team and situation within a season.
    team = defaultdict(lambda: [0, 0, 0])
    current_season = None
    rows = []
    for (season, week), batch in sorted(by_week.items()):
        if season != current_season:
            team.clear()
            current_season = season
        for game in batch:
            if season < from_season:
                continue
            for context in CONTEXTS:
                h_off = team[(game["home_team"], "offense", context)]
                a_off = team[(game["away_team"], "offense", context)]
                h_def = team[(game["home_team"], "defense", context)]
                a_def = team[(game["away_team"], "defense", context)]
                rows.append({"game_id": game["game_id"], "season": season, "week": week, "cutoff": f"before_{season}_week_{week}", "context": context,
                             "home_team": game["home_team"], "away_team": game["away_team"],
                             "home_off_plays": h_off[0], "home_off_pass_rate": rate(h_off[1], h_off[0]), "home_off_success_rate": rate(h_off[2], h_off[0]),
                             "away_def_plays": a_def[0], "away_def_pass_faced_rate": rate(a_def[1], a_def[0]), "away_def_success_allowed_rate": rate(a_def[2], a_def[0]),
                             "away_off_plays": a_off[0], "away_off_pass_rate": rate(a_off[1], a_off[0]), "away_off_success_rate": rate(a_off[2], a_off[0]),
                             "home_def_plays": h_def[0], "home_def_pass_faced_rate": rate(h_def[1], h_def[0]), "home_def_success_allowed_rate": rate(h_def[2], h_def[0]),
                             "home_score": game["home_score"], "away_score": game["away_score"]})
        # Update only after all games in this week were snapshotted.
        for offense, defense, context, values in by_week_plays[(season, week)]:
            for side, club in (("offense", offense), ("defense", defense)):
                dest = team[(club, side, context)]
                for i in range(3):
                    dest[i] += values[i]
    output = ROOT / "data" / "features" / f"situations-{from_season}-{through_season}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {"created_utc": datetime.now(timezone.utc).isoformat(), "source_schedule": source.name, "range": [from_season, through_season], "rows": len(rows), "games": len(rows) // len(CONTEXTS), "contexts": CONTEXTS, "first_week_zero_sample_rows": sum(r["context"] == "all" and r["home_off_plays"] == 0 and r["away_off_plays"] == 0 for r in rows), "definition": "Only prior weeks of same season; run/pass plays with valid down, distance, field position, and yards; success thresholds 40/60/100 percent by down; no current-week PBP."}
    output.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"file": str(output), **report}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-season", type=int, default=2005)
    parser.add_argument("--through-season", type=int, default=2025)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    sources = sorted(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)
    source = args.source or (sources[-1] if sources else None)
    if not source:
        parser.error("Missing schedules; run python -m nfl_forecast fetch")
    build(args.from_season, args.through_season, source)


if __name__ == "__main__":
    main()
