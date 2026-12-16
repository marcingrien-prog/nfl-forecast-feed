import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
URL = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
FIELDS = ("game_id", "season", "game_type", "week", "gameday", "home_team", "away_team", "home_score", "away_score")


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    req = Request(URL, headers={"User-Agent": "nfl-forecast-lab/0.1"})
    with urlopen(req, timeout=90) as response:
        content = response.read()
        final_url = response.url
    header = content.splitlines()[0].decode("utf-8-sig")
    if not set(FIELDS).issubset(set(next(csv.reader([header])))):
        raise ValueError("Nieoczekiwany schemat games.csv")
    sha = hashlib.sha256(content).hexdigest()
    target = RAW / f"games-{sha[:16]}.csv"
    if not target.exists():
        target.write_bytes(content)
    manifest = {"source_url": URL, "resolved_host": urlsplit(final_url).hostname, "retrieved_utc": datetime.now(timezone.utc).isoformat(), "sha256": sha, "bytes": len(content), "file": target.name, "license_reference": "https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md"}
    (RAW / f"games-{sha[:16]}.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


def load_games(path):
    games = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not set(FIELDS).issubset(reader.fieldnames or []):
            raise ValueError("Brak wymaganych kolumn")
        for row in reader:
            if row["game_type"] != "REG":
                continue
            if not row["home_score"] or not row["away_score"]:
                continue
            if row["game_id"] in seen:
                raise ValueError(f"Powtórzony game_id: {row['game_id']}")
            seen.add(row["game_id"])
            games.append({"game_id": row["game_id"], "season": int(row["season"]), "week": int(row["week"]), "gameday": row["gameday"], "home_team": row["home_team"], "away_team": row["away_team"], "home_score": int(row["home_score"]), "away_score": int(row["away_score"])})
    return sorted(games, key=lambda g: (g["season"], g["week"], g["game_id"]))


def metrics(rows):
    if not rows:
        return None
    n = len(rows)
    return {"games": n, "brier": sum((r["prob_home"] - r["outcome_home"]) ** 2 for r in rows) / n, "log_loss": -sum(r["outcome_home"] * math.log(r["prob_home"]) + (1 - r["outcome_home"]) * math.log1p(-r["prob_home"]) for r in rows) / n}


def backtest(path, from_season, through_season):
    games = load_games(path)
    ratings = defaultdict(lambda: 1500.0)
    rows = []
    previous_season = None
    weeks = defaultdict(list)
    for game in games:
        if game["season"] <= through_season:
            weeks[(game["season"], game["week"])].append(game)
    for (season, week), batch in sorted(weeks.items()):
        if previous_season is not None and season != previous_season:
            for team in ratings:
                ratings[team] = 1500 + (ratings[team] - 1500) * (2 / 3)
        previous_season = season
        pending = []
        for game in batch:
            home, away = game["home_team"], game["away_team"]
            home_before, away_before = ratings[home], ratings[away]
            p = 1 / (1 + 10 ** (-(home_before + 65 - away_before) / 400))
            outcome = 1.0 if game["home_score"] > game["away_score"] else 0.0 if game["home_score"] < game["away_score"] else 0.5
            if season >= from_season:
                rows.append({**game, "cutoff_season": season, "cutoff_week": week, "elo_home_pre": home_before, "elo_away_pre": away_before, "prob_home": p, "outcome_home": outcome})
            pending.append((home, away, 20 * (outcome - p)))
        for home, away, delta in pending:
            ratings[home] += delta
            ratings[away] -= delta
    if not rows:
        raise ValueError("Brak zakończonych meczów REG w wybranym zakresie")
    by_season = defaultdict(list)
    bins = defaultdict(list)
    for row in rows:
        by_season[row["season"]].append(row)
        bins[min(9, int(row["prob_home"] * 10))].append(row)
    report = {"source_file": path.name, "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "parameters": {"initial_elo": 1500, "home_advantage": 65, "k": 20, "season_reversion_fraction": 1 / 3}, "range": [from_season, through_season], "overall": metrics(rows), "by_season": {str(k): metrics(v) for k, v in sorted(by_season.items())}, "calibration": [{"bin": i, "games": len(bins[i]), "mean_predicted": sum(r["prob_home"] for r in bins[i]) / len(bins[i]) if bins[i] else None, "mean_observed": sum(r["outcome_home"] for r in bins[i]) / len(bins[i]) if bins[i] else None} for i in range(10)]}
    run = ROOT / "data" / "runs" / f"{report['source_sha256'][:16]}-{from_season}-{through_season}"
    run.mkdir(parents=True, exist_ok=True)
    with (run / "predictions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (run / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"run": str(run), "overall": report["overall"]}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch")
    bt = sub.add_parser("backtest")
    bt.add_argument("--source", type=Path)
    bt.add_argument("--from-season", type=int, default=2005)
    bt.add_argument("--through-season", type=int, default=2025)
    args = parser.parse_args()
    if args.command == "fetch":
        fetch()
    else:
        sources = sorted(RAW.glob("games-*.csv"), key=lambda p: p.stat().st_mtime)
        source = args.source or (sources[-1] if sources else None)
        if source is None:
            parser.error("Najpierw wykonaj fetch lub podaj --source")
        if args.from_season > args.through_season:
            parser.error("Nieprawidłowy zakres sezonów")
        backtest(source, args.from_season, args.through_season)


if __name__ == "__main__":
    main()
