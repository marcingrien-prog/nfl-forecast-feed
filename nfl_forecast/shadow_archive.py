"""Freeze paired regular-season forecasts before kickoff and score final results."""

import csv
import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from .shadow_points_report import paired_scorecard

EASTERN = ZoneInfo("America/New_York")
DIRECTORY = Path("public/experiments/shadow-v1")
LOG_EPSILON = 1e-15
NORMAL_80 = NormalDist().inv_cdf(0.9)
BALANCED_LIMIT = 0.55 + 1e-10
MARKET_WEIGHT = 0.25


def is_balanced(p_home):
    return 0 <= p_home <= 1 and max(p_home, 1 - p_home) <= BALANCED_LIMIT


def _schedule(source):
    with Path(source).open(newline="", encoding="utf-8-sig") as handle:
        return {r["game_id"]: r for r in csv.DictReader(handle) if r["game_type"] == "REG"}


def _archive(root):
    path = Path(root) / DIRECTORY / "forecasts.jsonl"
    if not path.exists():
        return path, b"", []
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise ValueError(f"Incomplete final forecast row in {path}")
    rows = [json.loads(line) for line in data.splitlines()]
    if len({r["game_id"] for r in rows}) != len(rows):
        raise ValueError(f"Duplicate game IDs in {path}")
    return path, data, rows


def _eligible_week(schedule, archived, season, week, now):
    target = {
        game_id: row for game_id, row in schedule.items()
        if (row["season"], row["week"]) == (str(season), str(week))
    }
    if not target or set(target) & {r["game_id"] for r in archived}:
        return {}, None
    if any(row["home_score"] or row["away_score"] for row in target.values()):
        return {}, None
    try:
        kickoff = min(datetime.strptime(f"{row['gameday']} {row['gametime']}", "%Y-%m-%d %H:%M")
                      .replace(tzinfo=EASTERN).astimezone(timezone.utc) for row in target.values())
    except ValueError:
        # A missing kickoff could hide an earlier start. Wait for a complete schedule.
        return {}, None
    if now >= kickoff:
        return {}, None
    return target, kickoff


def _utc(now):
    if now is None:
        return datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("now must carry a timezone")
    return now.astimezone(timezone.utc)


def eligible(root, source, season, week, *, now=None):
    """Return whether the entire week can still be frozen as one batch."""
    _, _, archived = _archive(root)
    target, _ = _eligible_week(_schedule(source), archived, season, week, _utc(now))
    return bool(target)


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True)


def _write(path, data):
    """Replace only when content differs; do not expose a partial file."""
    if path.exists() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _number(value, *, probability=False):
    value = float(value)
    if not math.isfinite(value) or value < 0 or (probability and value > 1):
        raise ValueError(f"Invalid shadow forecast value: {value}")
    return value


def _point_fields(values):
    result = {f"{side}_points": _number(values[f"{side}_points"]) for side in ("home", "away")}
    for side in ("home", "away"):
        low, high = (f"{side}_points_80_{bound}" for bound in ("low", "high"))
        if low in values and high in values:
            result[low], result[high] = _number(values[low]), _number(values[high])
            if result[low] > result[high]:
                raise ValueError(f"Invalid {side} points interval")
    return result


def _market_probability(game):
    implied = []
    for side in ("home", "away"):
        try:
            price = float(game.get(f"{side}_moneyline") or "")
        except ValueError:
            return None
        if not math.isfinite(price) or abs(price) < 100:
            return None
        implied.append(100 / (100 + price) if price > 0 else -price / (100 - price))
    home, away = implied
    return home / (home + away)


def _market_snapshot(value, recorded_at):
    # This is the time we obtained the schedule, not the bookmaker's quote time.
    if not value:
        return None
    try:
        snapshot = datetime.fromisoformat(value)
    except ValueError:
        return None
    if snapshot.utcoffset() is None or snapshot > recorded_at:
        return None
    return snapshot.astimezone(timezone.utc).isoformat()


def record(root, source, season, week, forecasts, points, drives, *, qb=None, possessions=None,
           balanced=None, qb_scenarios=None, market_snapshot_utc=None, now=None, provenance=None):
    """Freeze paired forecasts once, then score the archive using this schedule."""
    source = Path(source)
    schedule = _schedule(source)
    path, original, archived = _archive(root)
    recorded_at = _utc(now)
    target, kickoff = _eligible_week(schedule, archived, season, week, recorded_at)
    if not target:
        _scorecard(root, schedule, archived)
        return 0

    baseline = {r["game_id"]: r for r in forecasts}
    if (len(baseline) != len(forecasts) or set(baseline) != set(target)
            or set(points) != set(target) or set(drives) != set(target)):
        raise ValueError("Every scheduled game must have exactly one paired forecast")
    if qb and set(qb) != set(target):
        raise ValueError("The QB experiment must cover the entire schedule")
    if qb_scenarios and set(qb_scenarios) != set(target):
        raise ValueError("The QB scenario experiment must cover the entire schedule")
    if possessions and set(possessions) != set(target):
        raise ValueError("The possessions experiment must cover the entire schedule")
    if balanced and set(balanced) != {game_id for game_id, row in baseline.items()
                                     if is_balanced(float(row["prob_home"]))}:
        raise ValueError("The balanced experiment must cover all and only qualifying games")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    market_snapshot = _market_snapshot(market_snapshot_utc, recorded_at)
    rows = []
    for game_id, game in sorted(target.items()):
        row = baseline[game_id]
        if (row["home_team"], row["away_team"]) != (game["home_team"], game["away_team"]):
            raise ValueError(f"Forecast team order differs from schedule for {game_id}")
        if row.get("source_sha256", digest) != digest:
            raise ValueError(f"Forecast source differs from schedule for {game_id}")
        rows.append({
            "game_id": game_id, "season": season, "week": week,
            "home_team": game["home_team"], "away_team": game["away_team"],
            "recorded_utc": recorded_at.isoformat(),
            "week_first_kickoff_utc": kickoff.isoformat(),
            "source_sha256": digest,
            "baseline": {"prob_home": _number(row["prob_home"], probability=True), **_point_fields(row)},
            "candidate_points": _point_fields(points[game_id]),
            "candidate_drives": {"prob_home": _number(drives[game_id], probability=True)},
        })
        if provenance is not None:
            rows[-1]["provenance"] = provenance
        if qb:
            candidate = qb[game_id]
            rated = candidate["rated_sides"]
            if rated not in (0, 1, 2):
                raise ValueError(f"Invalid number of rated sides for {game_id}")
            rows[-1]["candidate_qb"] = {
                "prob_home": _number(candidate["prob_home"], probability=True), "rated_sides": rated,
            }
        if qb_scenarios:
            candidate = qb_scenarios[game_id]
            rows[-1]["qb_scenarios"] = {
                "prob_home": _number(candidate["prob_home"], probability=True),
                "chart_sides": candidate["chart_sides"], "chart_change": candidate["chart_change"],
            }
        if possessions:
            rows[-1]["possessions"] = {
                key: _number(possessions[game_id][key]) for key in ("baseline", "predicted")
            }
        if balanced and game_id in balanced:
            candidate = balanced[game_id]
            elo, situational = (_number(row[f"prob_home_{model}"], probability=True)
                                for model in ("elo", "situational"))
            rows[-1]["balanced"] = {"disagree": (elo - 0.5) * (situational - 0.5) < 0,
                                     "nearest_game_ids": candidate["nearest_game_ids"]}
            for name in ("models_only", "similar_games"):
                rows[-1][f"balanced_{name}"] = {"prob_home": _number(candidate[name], probability=True)}
        if market_snapshot is not None:
            rows[-1]["market_snapshot_utc"] = market_snapshot
            market = _market_probability(game)
            if market is not None:
                original_p = rows[-1]["baseline"]["prob_home"]
                rows[-1]["market"] = {"prob_home": market}
                rows[-1]["market_blend"] = {"prob_home": (1 - MARKET_WEIGHT) * original_p + MARKET_WEIGHT * market}
                rows[-1]["model_on_market"] = {"prob_home": (1 - MARKET_WEIGHT) * market + MARKET_WEIGHT * original_p}
    if _utc(now) >= kickoff:
        _scorecard(root, schedule, archived)
        return 0
    appended = "".join(_json(row) + "\n" for row in rows).encode("utf-8")
    _write(path, original + appended)
    _scorecard(root, schedule, archived + rows)
    return len(rows)


def refresh(root, source, *, actual_possessions=None):
    """Update paired metrics after more results arrive, including after REG ends."""
    _, _, rows = _archive(root)
    _scorecard(root, _schedule(source), rows, actual_possessions=actual_possessions)


def _winner_metrics(games, model, *, count_picks=False):
    errors = []
    losses = []
    hits = []
    for row, home, away in games:
        truth = 1.0 if home > away else 0.0 if home < away else 0.5
        p = row[model]["prob_home"]
        log_p = min(1 - LOG_EPSILON, max(LOG_EPSILON, p))
        errors.append((p - truth) ** 2)
        losses.append(-truth * math.log(log_p) - (1 - truth) * math.log1p(-log_p))
        if truth != 0.5 and (p != 0.5 or not count_picks):
            hits.append(int((p >= 0.5) == truth))
    metrics = {"brier": _mean(errors), "log_loss": _mean(losses), "accuracy": _mean(hits)}
    if count_picks:
        metrics.update(correct=sum(hits), picked=len(hits))
    return metrics


def _points_metrics(games, model):
    home_errors = []
    away_errors = []
    covered = []
    widths = []
    crps = []
    for row, home, away in games:
        values = row[model]
        home_errors.append(abs(values["home_points"] - home))
        away_errors.append(abs(values["away_points"] - away))
        for side, actual in (("home", home), ("away", away)):
            low, high = (f"{side}_points_80_{bound}" for bound in ("low", "high"))
            if low in values and high in values:
                covered.append(int(values[low] <= actual <= values[high]))
                widths.append(values[high] - values[low])
                # The upper endpoint preserves the model's normal scale even
                # when the lower endpoint has been clipped to zero.
                mean = values[f"{side}_points"]
                scale = (values[high] - mean) / NORMAL_80
                if scale > 0:
                    z = (actual - mean) / scale
                    crps.append(scale * (z * math.erf(z / math.sqrt(2))
                                         + math.sqrt(2 / math.pi) * math.exp(-z * z / 2)
                                         - 1 / math.sqrt(math.pi)))
    return {
        "home_mae": _mean(home_errors), "away_mae": _mean(away_errors),
        "per_team_mae": _mean(home_errors + away_errors),
        "coverage80": _mean(covered), "intervals": len(covered),
        "mean_width80": _mean(widths), "crps_normal": _mean(crps), "crps_scores": len(crps),
    }


def _mean(values):
    return math.fsum(values) / len(values) if values else None


def _market_scorecard(rows, completed):
    result = {}
    for label in ("all", "balanced", "balanced_disagreement"):
        considered = {row["game_id"] for row in rows if "market_snapshot_utc" in row
                      and (label == "all" or is_balanced(row["baseline"]["prob_home"]))
                      and (label != "balanced_disagreement" or (
                          "market" in row and (row["baseline"]["prob_home"] - .5)
                          * (row["market"]["prob_home"] - .5) < 0))}
        available = {row["game_id"] for row in rows if row["game_id"] in considered and "market" in row}
        final = [(row, home, away) for row, home, away in completed if row["game_id"] in available]
        comparable = [(row, home, away) for row, home, away in final if home != away]
        reverse = [entry for entry in comparable if "model_on_market" in entry[0]]
        result[label] = {
            "forecast_games": len(considered),
            "market_available": len(available),
            "market_missing": len(considered - available),
            "completed_paired_games": len(comparable),
            "ties_excluded": len(final) - len(comparable),
            **{name: _winner_metrics(comparable, key, count_picks=True) for name, key in (
                ("baseline", "baseline"), ("market", "market"), ("blend", "market_blend"),
            )},
            "model_on_market_comparison": {
                "completed_paired_games": len(reverse),
                "market": _winner_metrics(reverse, "market", count_picks=True),
                "candidate": _winner_metrics(reverse, "model_on_market", count_picks=True),
            },
        }
    return result


def _scorecard(root, schedule, rows, *, actual_possessions=None):
    completed = []
    unmatchable = []
    for row in rows:
        result = schedule.get(row["game_id"])
        if result is None or any(row[key] != result[key] for key in ("home_team", "away_team")):
            unmatchable.append(row["game_id"])
            continue
        if result["home_score"] and result["away_score"]:
            completed.append((row, _number(result["home_score"]), _number(result["away_score"])))
    scores = {
        "schema_version": 1,
        "forecast_games": len(rows),
        "completed_games": len(completed),
        "pending_games": len(rows) - len(completed) - len(unmatchable),
        "unmatched_game_ids": sorted(unmatchable),
        "decisive_games": sum(home != away for _, home, away in completed),
        "ties": sum(home == away for _, home, away in completed),
        "winner": {"baseline": _winner_metrics(completed, "baseline"),
                   "candidate": _winner_metrics(completed, "candidate_drives")},
        "points": {"baseline": _points_metrics(completed, "baseline"),
                   "candidate": _points_metrics(completed, "candidate_points"),
                   "paired": paired_scorecard(completed)},
    }
    qb_rows = [item for item in completed if "candidate_qb" in item[0]]
    qb_rated = [item for item in qb_rows if item[0]["candidate_qb"]["rated_sides"] == 2]
    scores["quarterback"] = {
        "forecast_games": sum("candidate_qb" in row for row in rows),
        "completed_games": len(qb_rows),
        "baseline": _winner_metrics(qb_rows, "baseline"),
        "candidate": _winner_metrics(qb_rows, "candidate_qb"),
        "both_sides_rated": {
            "completed_games": len(qb_rated),
            "baseline": _winner_metrics(qb_rated, "baseline"),
            "candidate": _winner_metrics(qb_rated, "candidate_qb"),
        },
    }
    chart_pairs = [entry for entry in qb_rows if entry[0].get("qb_scenarios", {}).get("chart_sides", 0)]
    scores["quarterback"]["lineup_scenarios"] = {}
    for label in ("with_chart", "starter_disagreement"):
        cohort = [entry for entry in chart_pairs
                  if label == "with_chart" or entry[0]["qb_scenarios"]["chart_change"]]
        scores["quarterback"]["lineup_scenarios"][label] = {
            "completed_paired_games": len(cohort),
            **{name: _winner_metrics(cohort, key, count_picks=True) for name, key in (
                ("baseline", "baseline"), ("previous_qb", "candidate_qb"), ("scenarios", "qb_scenarios"),
            )},
        }
    balanced_rows = [entry for entry in completed if "balanced" in entry[0]]
    scores["balanced"] = {}
    for label in ("all", "disagree"):
        cohort = [entry for entry in balanced_rows if label == "all" or entry[0]["balanced"]["disagree"]]
        archived_count = sum("balanced" in row and (label == "all" or row["balanced"]["disagree"])
                             for row in rows)
        scores["balanced"][label] = {
            "forecast_games": archived_count,
            "completed_games": len(cohort),
            **{name: _winner_metrics(cohort, key, count_picks=True) for name, key in (
                ("baseline", "baseline"), ("models_only", "balanced_models_only"),
                ("similar_games", "balanced_similar_games"),
            )},
        }
    path = Path(root) / DIRECTORY / "scorecard.json"
    previous_counts = {}
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        previous_counts = previous.get("possessions", {}).get("actual_by_game", {})
    counts = {**previous_counts, **(actual_possessions or {})}
    possession_rows = [row for row, _, _ in completed
                       if "possessions" in row and row["game_id"] in counts]
    paired = {row["game_id"]: _number(counts[row["game_id"]]) for row in possession_rows}
    scores["possessions"] = {
        "forecast_games": sum("possessions" in row for row in rows),
        "completed_games_with_pbp": len(paired),
        "baseline_mae": _mean([abs(row["possessions"]["baseline"] - paired[row["game_id"]])
                               for row in possession_rows]),
        "candidate_mae": _mean([abs(row["possessions"]["predicted"] - paired[row["game_id"]])
                                for row in possession_rows]),
        "actual_by_game": paired,
    }
    scores["market"] = _market_scorecard(rows, completed)
    _write(path, (_json(scores) + "\n").encode("utf-8"))

