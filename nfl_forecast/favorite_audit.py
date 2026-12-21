"""Read-only NFL forecast error audit, never used to change a production pick.

Separate frozen pregame signals from postgame outcomes. Historical threshold
comparisons use the same expanding-season blend as forecast_next.blend_weight.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

THRESHOLDS = (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85)
ROOT = Path(__file__).resolve().parents[1]
OUT = Path("public/experiments/favorite-risk-v1/report.json")


def probability(x):
    p = float(x)
    if not math.isfinite(p) or not 0 <= p <= 1:
        raise ValueError(f"Invalid probability: {x}")
    return p


def pick(p):
    return "home" if p > .5 else "away" if p < .5 else None


def dt(x):
    value = datetime.fromisoformat(x.replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("Missing timezone")
    return value


def index(rows):
    out = {}
    for row in rows:
        key = row["game_id"]
        if key in out:
            raise ValueError(f"Duplicate game: {key}")
        out[key] = row
    return out


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_optional(path, fallback):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else fallback


def signals(p, elo=None, situational=None, point_margin=None):
    """Only numeric information available before kickoff."""
    p = probability(p)
    side = pick(p)
    flags = []
    confidence = max(p, 1-p)
    if confidence <= .55:
        flags.append("near_coin_flip")
    if confidence < .65:
        flags.append("below_65_percent")
    agrees = None
    if elo is not None and situational is not None:
        a, b = pick(probability(elo)), pick(probability(situational))
        agrees = a is not None and a == b == side
        if not agrees:
            flags.append("components_no_consensus")
        if abs(float(elo)-float(situational)) >= .08:
            flags.append("component_gap_at_least_8pp")
    else:
        flags.append("missing_components")
    point_agrees = None
    if point_margin is not None:
        margin = float(point_margin)
        if not math.isfinite(margin):
            raise ValueError("Invalid point margin")
        point_agrees = ((margin > 0 and side == "home") or
                        (margin < 0 and side == "away"))
        if not point_agrees:
            flags.append("point_model_no_consensus")
    else:
        flags.append("missing_point_margin")
    return {"pick": side, "confidence": confidence, "component_consensus": agrees,
            "point_consensus": point_agrees, "flags": flags}


def roster_signals(snapshots, first_recorded):
    """Accept only internally consistent, timed, pre-kickoff snapshots.

    Do not infer availability from an empty inactive list. A depth-chart
    starter named inactive by an official source is a data conflict, not a
    reliable starter prediction and never a postgame feature.
    """
    eligible = []
    rejected = 0
    for s in snapshots:
        try:
            captured, kickoff = dt(s["recorded_utc"]), dt(s["kickoff_utc"])
            if not first_recorded <= captured < kickoff:
                rejected += 1
                continue
            eligible.append((captured, kickoff, s))
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected += 1
    if not eligible or len({entry[1] for entry in eligible}) != 1:
        return {"flags": ["no_consistent_pregame_roster_snapshot"],
                "rejected": rejected, "latest": None, "official": None}
    eligible.sort(key=lambda t: t[0])
    _, kick, last = eligible[-1]
    result = {"latest": last["recorded_utc"], "official": None, "flags": [],
              "rejected": rejected, "changes": [], "inactive_projected_roles": []}
    for _, _, s in eligible:
        result["changes"].extend(s.get("changes", []))
    if result["changes"]:
        result["flags"].append("reported_role_change")
    # Require source and publication time predating both capture and kickoff.
    valid_official = []
    for captured, _, s in eligible:
        official = s.get("official")
        try:
            if (s.get("stage") == "official" and official and official.get("url")
                    and dt(official["published_utc"]) <= captured < kick):
                valid_official.append(s)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    if not valid_official:
        result["flags"].append("official_availability_unverified")
        return result
    newest = valid_official[-1]
    result["official"] = newest["recorded_utc"]
    result["inactive_projected_roles"] = newest.get("inactive_roles", [])
    if result["inactive_projected_roles"]:
        result["flags"].append("official_inactive_projected_starter")
        if any(r.get("role") == "QB" for r in result["inactive_projected_roles"]):
            result["flags"].append("official_inactive_projected_qb")
    return result


def compare(archive, performance, intel=None, shadow=None):
    """Audit the original, frozen public model (not Android's private picks)."""
    intel, shadow = intel or {}, shadow or {}
    frozen = index(archive)
    results = []
    for scored in performance:
        gid = scored["game_id"]
        original = frozen.get(gid)
        if original is None:
            raise ValueError(f"Unarchived performance row: {gid}")
        first = dt(original["recorded_utc"])
        if first >= dt(original["week_first_kickoff_utc"]):
            raise ValueError(f"Forecast recorded too late: {gid}")
        if any(scored[k] != original[k] for k in ("home_team","away_team","season","week")):
            raise ValueError(f"Mismatched teams or round: {gid}")
        b = original["baseline"]
        p = probability(b["prob_home"])
        if not math.isclose(p, probability(scored["prob_home"]), abs_tol=1e-12):
            raise ValueError(f"Changed probability in performance: {gid}")
        comp = original.get("components", {})
        hm, am = float(b["home_points"]), float(b["away_points"])
        sig = signals(p, comp.get("elo"), comp.get("situational"), hm-am)
        roster = roster_signals(intel.get(gid, []), first)
        side = sig["pick"]
        row = dict(game_id=gid, season=original["season"], week=original["week"],
                   home_team=original["home_team"], away_team=original["away_team"],
                   recorded_utc=original["recorded_utc"], prob_home=p,
                   probability_elo=comp.get("elo"), probability_situational=comp.get("situational"),
                   favorite=original[side+"_team"] if side else None,
                   predicted_home_points=hm, predicted_away_points=am, **sig,
                   pregame_roster=roster, outcome_status=scored["status"])
        # Preserve evidence streams separately. No roster or results-based pick recalculation.
        candidate = shadow.get(gid)
        if candidate and candidate.get("baseline", {}).get("prob_home") == p:
            try:
                if (dt(candidate["recorded_utc"]) < dt(original["week_first_kickoff_utc"])
                        and candidate["home_team"] == original["home_team"]
                        and candidate["away_team"] == original["away_team"]):
                    row["shadow_drive_probability"] = probability(candidate["candidate_drives"]["prob_home"])
            except (KeyError, ValueError, TypeError):
                pass
        if scored["status"] in ("hit", "miss", "tie", "no_pick"):
            h, a = int(scored["home_score"]), int(scored["away_score"])
            truth = 1.0 if h > a else 0.0 if h < a else .5
            verdict = "tie" if truth == .5 else "no_pick" if side is None else (
                "hit" if pick(truth) == side else "miss")
            if verdict != scored["status"]:
                raise ValueError(f"Inconsistent final outcome: {gid}")
            row.update(outcome_home=truth, actual_home_score=h, actual_away_score=a,
                       home_point_error=h-hm, away_point_error=a-am,
                       margin_error=(h-a)-(hm-am))
            if side:
                fav, opp = ((h,a) if side == "home" else (a,h))
                pred_fav, pred_opp = ((hm,am) if side == "home" else (am,hm))
                row.update(favorite_point_error=fav-pred_fav,
                           opponent_point_error=opp-pred_opp,
                           actual_favorite_margin=fav-opp)
        results.append(row)
    return results


def wilson_lower(hits, n):
    if not n:
        return None
    z = 1.959963984540054
    p = hits / n
    return (p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)


def policies():
    # Fixed comparisons. Never select a winner from the evaluation week.
    for t in THRESHOLDS:
        for mode in ("threshold", "consensus"):
            yield t, mode


def selected(row, threshold, mode):
    return (row["pick"] is not None and row["confidence"] >= threshold and
            (mode == "threshold" or
             (row["component_consensus"] is True and row["point_consensus"] is True)))


def score(rows, threshold, mode):
    finished = [r for r in rows if r.get("outcome_home") in (0., .5, 1.)]
    kept = [r for r in finished if selected(r, threshold, mode)]
    hits = sum(pick(r["outcome_home"]) == r["pick"] for r in kept)
    ties = sum(r["outcome_home"] == .5 for r in kept)
    n = len(kept)
    return {"threshold": threshold, "mode": mode, "finished": len(finished),
            "selected": n, "hits": hits, "losses": n-hits-ties, "ties": ties,
            "coverage": n/len(finished) if finished else None,
            "accuracy_excluding_ties": hits/(n-ties) if n>ties else None,
            "win_rate_including_ties": hits/n if n else None,
            "wilson_95_lower_including_ties": wilson_lower(hits,n),
            "mean_confidence": math.fsum(r["confidence"] for r in kept)/n if n else None,
            "brier": math.fsum((r["prob_home"]-r["outcome_home"])**2 for r in kept)/n if n else None}


def scorecard(rows):
    return [score(rows, t, mode) for t, mode in policies()]


def reconstruct_history(rows):
    """Replay the annual blend on OOS component probabilities.

    Only previous seasons affect each season's blend. This is a reconstruction
    from present-day historical data, not a prospective archive.
    """
    by_year = defaultdict(list)
    index(rows)
    for r in rows:
        by_year[int(r["season"])].append(r)
    count, num, den = 0, 0., 0.
    weights, out = {}, []
    for year, games in sorted(by_year.items()):
        weight = .5 if count < 500 else min(1.,max(0.,num/den)) if den else 0.
        weights[str(year)] = weight
        for g in games:
            p_elo, p_sit = probability(g["prob_elo"]), probability(g["prob_home"])
            y = float(g["outcome_home"])
            if y not in (0., .5, 1.):
                raise ValueError("Invalid historical outcome")
            p = (1-weight)*p_elo+weight*p_sit
            sig = signals(p,p_elo,p_sit,float(g["home_pred"])-float(g["away_pred"]))
            out.append(dict(game_id=g["game_id"], season=year, outcome_home=y, prob_home=p, **sig))
        for g in games:
            y = float(g["outcome_home"])
            if y in (0.,1.):
                elo, sit = probability(g["prob_elo"]), probability(g["prob_home"])
                d = sit-elo
                count += 1
                num += (y-elo)*d
                den += d*d
    return out, weights


def history_report(path):
    if not path or not path.is_file():
        return {"status": "unavailable", "reason": "Missing annual OOS predictions; run cloud backtest first."}
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows, weights = reconstruct_history(list(csv.DictReader(f)))
    years = sorted({r["season"] for r in rows})
    return {"status":"reconstructed", "source":path.name, "years":years, "games":len(rows),
            "blend_weight_by_season":weights,
            "development_2005_2018":scorecard([r for r in rows if 2005<=r["season"]<=2018]),
            "holdout_2019_2025":scorecard([r for r in rows if 2019<=r["season"]<=2025]),
            "by_season":{str(year):scorecard([r for r in rows if r["season"]==year]) for year in years},
            "limitations":["revised historical source data, not frozen live snapshots",
                           "roster and shadow ballots excluded; no historical coverage",
                           "all policies are comparisons, not promoted or tuned on holdout"]}


def build(root, history=None):
    root = Path(root)
    public = root/"public"
    perf = json.loads((public/"performance.json").read_text(encoding="utf-8"))
    archive = jsonl(public/"performance/forecasts.jsonl")
    shadow_path = public/"experiments/shadow-v1/forecasts.jsonl"
    shadow = index(jsonl(shadow_path)) if shadow_path.is_file() else {}
    intel = read_optional(public/"intel/archive.json", {})
    rows = compare(archive, perf["games"], intel, shadow)
    rounds = sorted({(r["season"],r["week"]) for r in rows})
    return {"schema_version":1,"experiment":"favorite-risk-v1",
            "production_forecast_changed":False, "performance_checked_utc":perf["checked_utc"],
            "scope":"frozen public model only; Android private picks not available",
            "prematch_flags_are_not_causal_explanations":True,
            "policies":"threshold: probability only; consensus: probability, Elo, situation and point margin agree",
            "settled_scorecard":scorecard(rows),
            "round_scorecards":{f"{y}_{w:02}":scorecard([r for r in rows if (r["season"],r["week"])==(y,w)])
                                for y,w in rounds},
            "misses":[r for r in rows if r["outcome_status"]=="miss"],
            "games":rows, "historical":history_report(history)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--history", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.history is None:
        choices = sorted((args.root/"data/runs").glob("tuned-situational-2005-*/predictions.csv"))
        args.history = choices[-1] if choices else None
    result = build(args.root,args.history)
    target = args.output or args.root/OUT
    target.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(mode="w",encoding="utf-8",dir=target.parent,delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(result,handle,ensure_ascii=False,allow_nan=False,indent=2)
            handle.write("\n")
        except Exception:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp,target)
    finally:
        temp.unlink(missing_ok=True)
    print(f"{target}: {len(result['games'])} games, {len(result['misses'])} misses; historical={result['historical']['status']}")


if __name__ == "__main__":
    main()
