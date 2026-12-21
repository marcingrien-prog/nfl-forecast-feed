"""Measure whether a time-stamped depth chart can flag QB changes before kickoff."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib

from .favorite_form import kickoff
from .personnel_inputs import club


def prepare(entries):
    snapshots=defaultdict(set)
    for r in entries:
        ts=r["dt"]
        if isinstance(ts,str):
            ts=datetime.fromisoformat(ts.replace("Z","+00:00"))
        if not ts or ts.tzinfo is None:
            continue
        roster=snapshots[club(r["team"]),ts.astimezone(timezone.utc)]
        if r["pos_abb"]=="QB" and r["pos_rank"]==1:
            roster.add(r["gsis_id"])
    grouped=defaultdict(list)
    for (team,ts),ids in snapshots.items():
        grouped[team].append((ts,next(iter(ids)) if len(ids)==1 else None))
    return {team:sorted(rows) for team,rows in grouped.items()}


def as_of(grouped,team,cutoff):
    rows=grouped.get(club(team),[])
    i=bisect_right([x[0] for x in rows],cutoff)-1
    if i<0 or cutoff-rows[i][0]>timedelta(days=14):
        return None
    return rows[i][1]


def charts(root):
    from .shadow_qb_scenarios import get_chart
    import polars as pl
    out={};sha={}
    for year in (2025,2026):
        path=get_chart(root,year,download=True)
        if path is None:
            raise ValueError(f"No depth chart for {year}")
        sha[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
        out[year]=prepare(pl.read_parquet(path,columns=["team","dt","pos_abb","pos_rank","gsis_id"]).iter_rows(named=True))
    return out,sha


def audit(rows, schedule, snapshots):
    # The historic game log is used only to score whether QB1 actually started.
    games={g["game_id"]:g for g in schedule}
    out={}
    for horizon in ("week_cutoff","kickoff_minus_90m"):
        d=defaultdict(int)
        for r in rows:
            g=games[r["game_id"]]
            cutoff=(datetime.fromisoformat(r["cutoff"]) if horizon=="week_cutoff"
                    else kickoff(g)-timedelta(minutes=90))
            fav="home" if r["prob_home"]>.5 else "away"
            for side in ("home","away"):
                prev=r[side+"_previous"]
                actual=g.get(side+"_qb_id")
                if not prev or not actual:
                    continue
                d["eligible_team_games"]+=1
                d["actual_changes"]+=int(prev!=actual)
                candidate=as_of(snapshots[r["season"]],g[side+"_team"],cutoff)
                if not candidate:
                    continue
                d["with_chart"]+=1
                d["previous_correct"]+=int(prev==actual)
                d["chart_correct"]+=int(candidate==actual)
                if candidate!=prev:
                    d["alerts"]+=1
                    d["changes_detected"]+=int(prev!=actual)
                    d["right_replacement"]+=int(candidate==actual)
                    d["false_alarms"]+=int(prev==actual)
                    if side==fav and r["outcome_home"]!=.5:
                        lost=(r["outcome_home"]==0.)==(fav=="home")
                        d["favorite_alerts"]+=1
                        d["favorite_losses"]+=int(lost)
                        if max(r["prob_home"],1-r["prob_home"])>=.70:
                            d["strong_alerts"]+=1
                            d["strong_losses"]+=int(lost)
        out[horizon]=dict(d)
    return out
