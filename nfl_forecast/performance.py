"""Freeze the Android forecast before kickoff and compare it with final scores."""

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from . import shadow_archive
from .__main__ import ROOT


ARCHIVE = Path("public/performance/forecasts.jsonl")
REPORT = Path("public/performance.json")
COMPONENT_SEED = Path("performance_components_seed.json")
COMPONENTS = {"elo": "prob_home_elo", "situational": "prob_home_situational"}


def _read_archive(path):
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if len({r["game_id"] for r in rows}) != len(rows):
        raise ValueError(f"Duplicate forecast records in {path}")
    return rows


def _before_kickoff(record):
    return (datetime.fromisoformat(record["recorded_utc"])
            < datetime.fromisoformat(record["week_first_kickoff_utc"]))


def _points(game):
    return {key: shadow_archive._number(game[key]) for key in ("home_points", "away_points")}


def _winner(home, away):
    return "home" if home > away else "away" if away > home else None


def _components(game):
    return {model: shadow_archive._number(game[key], probability=True)
            for model, key in COMPONENTS.items() if game.get(key) is not None}


def _component_result(components, scores):
    actual = _winner(scores["home_score"], scores["away_score"]) if scores else None
    result = {}
    for model, probability in components.items():
        pick = _winner(probability, 1 - probability)
        if not scores:
            status = "pending"
        elif actual is None:
            status = "tie"
        elif pick is None:
            status = "no_pick"
        else:
            status = "hit" if pick == actual else "miss"
        result[model] = {"prob_home": probability, "pick": pick, "status": status}
    return result


def _enrich_archived_components(root, records):
    path = root / COMPONENT_SEED
    if not path.exists():
        return
    seed = json.loads(path.read_text(encoding="utf-8-sig"))
    committed = datetime.fromisoformat(seed["source_committed_utc"])
    for record in records:
        entry = seed["games"].get(record["game_id"])
        if (not entry or "components" in record
                or seed["source_sha256"] != record["source_sha256"]
                or entry["prob_home"] != record["baseline"]["prob_home"]
                or committed >= datetime.fromisoformat(record["week_first_kickoff_utc"])):
            continue
        record["components"] = {name: shadow_archive._number(entry[name], probability=True)
                                for name in COMPONENTS}
        record["components_source_commit"] = seed["source_commit"]


def _match(record, schedule):
    baseline = record["baseline"]
    home, away = record["home_team"], record["away_team"]
    p = float(baseline["prob_home"])
    predicted = _winner(p, 1 - p)
    if schedule is None or (home, away) != (schedule["home_team"], schedule["away_team"]):
        status = "unmatched"
        scores = {}
    elif not schedule["home_score"] or not schedule["away_score"]:
        status = "pending"
        scores = {}
    else:
        home_score = int(schedule["home_score"])
        away_score = int(schedule["away_score"])
        actual = _winner(home_score, away_score)
        if actual is None:
            status = "tie"
        elif predicted is None:
            status = "no_pick"
        else:
            status = "hit" if predicted == actual else "miss"
        scores = {"home_score": home_score, "away_score": away_score}
    result = {
        "game_id": record["game_id"], "season": record["season"], "week": record["week"],
        "game_date": schedule["gameday"] if schedule else None,
        "home_team": home, "away_team": away, "recorded_utc": record["recorded_utc"],
        "prob_home": p, **_points(baseline), "status": status, **scores,
    }
    if record.get("components"):
        result["components"] = _component_result(record["components"], scores)
    return result


def _component_summary(matches):
    summary = dict.fromkeys(("comparable", "elo_hits", "situational_hits", "disagreements",
                             "elo_disagreement_hits", "situational_disagreement_hits"), 0)
    for game in matches:
        components = game.get("components", {})
        elo, situational = (components.get(name, {}) for name in COMPONENTS)
        if any(model.get("status") not in {"hit", "miss"} for model in (elo, situational)):
            continue
        summary["comparable"] += 1
        summary["elo_hits"] += int(elo["status"] == "hit")
        summary["situational_hits"] += int(situational["status"] == "hit")
        if elo["pick"] != situational["pick"]:
            summary["disagreements"] += 1
            summary["elo_disagreement_hits"] += int(elo["status"] == "hit")
            summary["situational_disagreement_hits"] += int(situational["status"] == "hit")
    return summary


def _summary(matches):
    counts = dict.fromkeys(("hit", "miss", "tie", "no_pick", "pending", "unmatched"), 0)
    brier, errors = [], []
    for game in matches:
        counts[game["status"]] += 1
        if "home_score" not in game:
            continue
        outcome = _winner(game["home_score"], game["away_score"])
        truth = 1.0 if outcome == "home" else 0.0 if outcome == "away" else 0.5
        brier.append((game["prob_home"] - truth) ** 2)
        errors.extend(abs(game[f"{side}_points"] - game[f"{side}_score"]) for side in ("home", "away"))
    picked = counts["hit"] + counts["miss"]
    return {
        "games": len(matches), "completed": len(brier), **counts,
        "accuracy": counts["hit"] / picked if picked else None,
        "brier": math.fsum(brier) / len(brier) if brier else None,
        "point_mae": math.fsum(errors) / len(errors) if errors else None,
        "component_comparison": _component_summary(matches),
    }


def update(root, source, forecast=None, *, now=None):
    """Keep the first eligible published forecast and update the settled report."""
    root = Path(root)
    schedule = shadow_archive._schedule(source)
    records = _read_archive(root / ARCHIVE)
    seen = {r["game_id"] for r in records}
    shadow = _read_archive(root / shadow_archive.DIRECTORY / "forecasts.jsonl")
    for record in shadow:
        if record["game_id"] in seen or not _before_kickoff(record):
            continue
        keys = ("game_id", "season", "week", "home_team", "away_team", "recorded_utc",
                "week_first_kickoff_utc", "source_sha256", "baseline")
        records.append({k: record[k] for k in keys})
        seen.add(record["game_id"])

    if forecast:
        if forecast["source_sha256"] != hashlib.sha256(Path(source).read_bytes()).hexdigest():
            raise ValueError("Performance forecast and schedule snapshot do not match")
        captured = shadow_archive._utc(now)
        season, week = forecast["season"], forecast["week"]
        target, cutoff = shadow_archive._eligible_week(schedule, records, season, week, captured)
        games = {g["game_id"]: g for g in forecast["games"]}
        if target and set(games) == set(target) and shadow_archive._utc(now) < cutoff:
            for game_id, row in sorted(target.items()):
                game = games[game_id]
                if (game["home_team"], game["away_team"]) != (row["home_team"], row["away_team"]):
                    raise ValueError(f"Forecast team order differs from schedule for {game_id}")
                record = {
                    "game_id": game_id, "season": season, "week": week,
                    "home_team": row["home_team"], "away_team": row["away_team"],
                    "recorded_utc": captured.isoformat(), "week_first_kickoff_utc": cutoff.isoformat(),
                    "source_sha256": forecast["source_sha256"],
                    "baseline": {"prob_home": shadow_archive._number(game["prob_home"], probability=True),
                                 **_points(game)},
                }
                components = _components(game)
                if components:
                    record["components"] = components
                records.append(record)
    _enrich_archived_components(root, records)
    if records:
        content = "".join(shadow_archive._json(record) + "\n" for record in records)
        shadow_archive._write(root / ARCHIVE, content.encode("utf-8"))
    matches = [_match(record, schedule.get(record["game_id"])) for record in records]
    matches.sort(key=lambda g: (g["season"], g["week"], g["game_date"] or "", g["game_id"]), reverse=True)
    seasons = {str(year): _summary([g for g in matches if g["season"] == year])
               for year in sorted({g["season"] for g in matches}, reverse=True)}
    checked = datetime.now(timezone.utc) if now is None else now
    result = {"schema_version": 1, "checked_utc": checked.isoformat(), "summary": _summary(matches),
              "seasons": seasons, "games": matches}
    shadow_archive._write(root / REPORT, (shadow_archive._json(result) + "\n").encode("utf-8"))
    return result


def main():
    public = ROOT / "public"
    status = json.loads((public / "status.json").read_text(encoding="utf-8"))
    forecast = None
    if status["forecast_published"] and status["forecast_game_type"] == "REG":
        forecast = json.loads((public / "forecast.json").read_text(encoding="utf-8"))
    source = ROOT / "data" / "raw" / status["source_file"]
    result = update(ROOT, source, forecast)
    print(shadow_archive._json(result["summary"]))


if __name__ == "__main__":
    main()

