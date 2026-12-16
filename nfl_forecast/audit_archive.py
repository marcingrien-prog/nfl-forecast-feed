"""Check downloaded Parquet readability, schema, season span, and PBP coverage."""
import json
import csv
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "data" / "archive"
PBP_REQUIRED = {"game_id", "play_id", "season", "week", "season_type", "posteam", "defteam", "down", "ydstogo", "yardline_100", "score_differential", "game_seconds_remaining", "drive"}


def main():
    manifest = json.loads((ARCHIVE / "manifest.json").read_text(encoding="utf-8"))
    results = []
    for asset in manifest["assets"]:
        path = ROOT / asset["file"]
        row = {"tag": asset["tag"], "file": asset["file"], "bytes": asset["size"], "sha256": asset["sha256"]}
        try:
            scan = pl.scan_parquet(path)
            names = set(scan.collect_schema().names())
            row["rows"] = scan.select(pl.len()).collect().item()
            row["columns"] = len(names)
            if "season" in names:
                span = scan.select(pl.col("season").min().alias("first"), pl.col("season").max().alias("last")).collect().row(0)
                row["season_span"] = list(span)
            if asset["tag"] == "pbp":
                row["missing_required"] = sorted(PBP_REQUIRED - names)
                row["reg_games"] = scan.filter(pl.col("season_type") == "REG").select(pl.col("game_id").n_unique()).collect().item()
                row["situation_rows"] = scan.filter((pl.col("season_type") == "REG") & pl.col("posteam").is_not_null() & pl.col("defteam").is_not_null() & pl.col("down").is_not_null() & pl.col("ydstogo").is_not_null() & pl.col("yardline_100").is_not_null()).select(pl.len()).collect().item()
            row["status"] = "ok"
        except Exception as exc:
            row["status"] = "failed"
            row["error"] = str(exc)
        results.append(row)
    by_tag = defaultdict(lambda: {"files": 0, "rows": 0, "bytes": 0, "failed": 0})
    for row in results:
        group = by_tag[row["tag"]]
        group["files"] += 1
        group["rows"] += row.get("rows", 0)
        group["bytes"] += row["bytes"]
        group["failed"] += row["status"] != "ok"
    schedules = sorted((ROOT / "data" / "raw").glob("games-*.csv"))
    schedule_ids = defaultdict(set)
    if schedules:
        with schedules[-1].open(encoding="utf-8-sig", newline="") as handle:
            for game in csv.DictReader(handle):
                if game["game_type"] == "REG" and game["home_score"] and game["away_score"]:
                    schedule_ids[int(game["season"])].add(game["game_id"])
    pbp_coverage = []
    for row in results:
        if row["tag"] != "pbp" or row["status"] != "ok":
            continue
        path = ROOT / row["file"]
        frame = pl.scan_parquet(path).filter(pl.col("season_type") == "REG").select("season", "game_id").unique().collect()
        for season in frame["season"].unique().to_list():
            ids = set(frame.filter(pl.col("season") == season)["game_id"].to_list())
            expected = schedule_ids.get(season, set())
            pbp_coverage.append({"season": season, "pbp_games": len(ids), "completed_schedule_games": len(expected), "missing_pbp": sorted(expected - ids), "extra_pbp": sorted(ids - expected)})
    report = {"audited_utc": datetime.now(timezone.utc).isoformat(), "files": len(results), "failed": sum(r["status"] != "ok" for r in results), "by_tag": dict(sorted(by_tag.items())), "pbp_coverage": sorted(pbp_coverage, key=lambda x: x["season"]), "details": results}
    (ARCHIVE / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("details", "pbp_coverage")}, indent=2))
    print("PBP schedule discrepancies:", [(x["season"], len(x["missing_pbp"]), len(x["extra_pbp"])) for x in report["pbp_coverage"] if x["missing_pbp"] or x["extra_pbp"]])
    if report["failed"] or any(r.get("missing_required") for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
