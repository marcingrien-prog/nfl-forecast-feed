"""Exploratory audit of QB changes, depth-chart alerts and season finales.

The official depth chart and the historical schedule's QB field answer
different questions. Only a timestamped chart can trigger a prospective
QB alert here. No forecast, schedule or production archive is modified.
"""
from collections import defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path
import json

from .favorite_audit import index, reconstruct_history
from .favorite_form import read_csv, kickoff
from .personnel_charts import charts, as_of
from .personnel_inputs import club

ROOT = Path(__file__).resolve().parents[1]
OUT = Path("public/experiments/favorite-risk-v1/qb-context.json")
# Documented seeding locks before the final regular season round. Study only:
# inclusion is conditioned on a baseline favorite >=70% in the 2019-25 review.
LOCKS = {2019: {"MIN","BUF","BAL"}, 2020: {"KC"}, 2021: {"GB"}, 2022: set(),
         2023: {"BAL","SF"}, 2024: {"BUF","PHI"}, 2025: set()}


def load_plays(path):
    import polars as pl
    # First identifiable dropback is a consistency check, not an official starter.
    plays = (pl.scan_parquet(path).filter(
        (pl.col("season_type")=="REG") & (pl.col("qb_dropback")==1)
        & pl.col("play_type").is_in(["pass","run"])
        & pl.col("posteam").is_not_null() & pl.col("passer_player_id").is_not_null()
        & pl.col("epa").is_not_null())
        .group_by("game_id","posteam","passer_player_id")
        .agg(pl.col("play_id").min().alias("first"),
             pl.col("epa").clip(-5,5).sum().alias("sum_epa"),pl.len().alias("n"))
        .sort("game_id","posteam","first","passer_player_id").collect())
    for game,team,pid,_,epa,n in plays.iter_rows():
        yield (game,club(team)),(pid,float(epa),int(n))


def rate(samples,pid):
    rows = samples.get(pid,())
    n=sum(v[1] for v in rows)
    return sum(v[0] for v in rows)/(n+150),n


def contrast(samples,prev,candidate):
    if not prev or not candidate:
        return "missing",None
    if prev==candidate:
        return "same",0.
    old,old_n=rate(samples,prev)
    new,new_n=rate(samples,candidate)
    if min(old_n,new_n)<100:
        return "limited_history",None
    return ("lower" if new<old else "higher_or_equal"),new-old


def rows_for_study(schedule,base,plays,snapshots):
    weeks=defaultdict(list)
    for g in schedule:
        year,w=int(g["season"]),int(g["week"])
        if g["game_type"]!="REG" or not g["home_score"] or not g["away_score"]:
            continue
        if not (2002<=year<=2026) or (year==2026 and w>14):
            continue
        weeks[year,w].append((kickoff(g),g))
    samples=defaultdict(lambda:deque(maxlen=16))
    history=defaultdict(lambda:deque(maxlen=6))
    result=[];pending=[]
    for (year,week),batch in sorted(weeks.items()):
        cutoff=min(x[0] for x in batch)-timedelta(hours=24)
        ready=sorted([e for e in pending if e[0]<=cutoff],key=lambda e:(e[0],e[1]))
        pending=[e for e in pending if e[0]>cutoff]
        for _,gid,season,team,qid in ready:
            history[season,team].append(qid)
            for pid,value,n in plays.get((gid,team),()):
                samples[pid].append((value,n))
        for t,g in batch:
            gid=g["game_id"]
            for side in ("home","away"):
                pending.append((t+timedelta(hours=48),gid,year,club(g[side+"_team"]),g.get(side+"_qb_id")))
            if gid not in base:
                continue
            b=base[gid]
            p=b["prob_home"]
            favorite="home" if p>.5 else "away"
            rival="away" if favorite=="home" else "home"
            y=b["outcome_home"]
            score=int(g["home_score"])-int(g["away_score"])
            if y!=(1. if score>0 else 0. if score<0 else .5):
                raise ValueError(f"Outcome mismatch {gid}")
            fav=club(g[favorite+"_team"])
            final=week==(17 if year<=2020 else 18)
            row=dict(game_id=gid,season=year,week=week,final=final,team=fav,
                     prior_cutoff=cutoff.isoformat(),confidence=max(p,1-p),
                     lost=None if y==.5 or p==.5 else (p>.5)!=(y==1.),
                     lock=(fav in LOCKS[year]) if year in LOCKS and final and max(p,1-p)>=.7 else None)
            for name,side in (("favorite",favorite),("opponent",rival)):
                team=club(g[side+"_team"])
                h=list(history[year,team])
                prev=h[-1] if h else None
                field=g[side+"_qb_id"]
                records=plays.get((gid,team),[])
                first=records[0][0] if records else None
                late=t-timedelta(minutes=90)
                chart=as_of(snapshots.get(year,{}),team,late)
                gap,delta=contrast(samples,prev,chart)
                hindsight,value=contrast(samples,prev,field)
                row[name]=dict(previous=prev,listed=field,first_passer=first,
                    changed=(field!=prev) if prev and field else None,
                    prior_six_previous=h.count(prev) if prev else None,
                    prior_six_incoming=h.count(field) if field else None,
                    prior_games=len(h),listed_vs_prior=hindsight,listed_delta=value,
                    chart=chart,chart_vs_prior=gap,chart_delta=delta,
                    prior_plays=rate(samples,prev)[1],listed_plays=rate(samples,field)[1])
            result.append(row)
    return result


def summarize(rows):
    sample=[r for r in rows if r["lost"] is not None]
    return dict(n=len(sample),losses=sum(r["lost"] for r in sample),
                correct=sum(not r["lost"] for r in sample),
                expected_losses=round(sum(1-r["confidence"] for r in sample),3),
                ties_or_no_pick=len(rows)-len(sample))


def split(rows,fn):
    groups=defaultdict(list)
    for r in rows:
        groups[fn(r)].append(r)
    return {k:summarize(v) for k,v in sorted(groups.items())}


def only_fav(r):
    return r["favorite"]["changed"] is True and r["opponent"]["changed"] is False


def familiarity(r):
    q=r["favorite"]
    if q["prior_six_incoming"]>0:
        return "returning_to_team_in_last_six"
    if q["prior_six_previous"]>=4:
        return "established_to_new"
    return "other_change"


def review(rows):
    strong=[r for r in rows if r["confidence"]>=.7]
    finals=[r for r in strong if r["final"]]
    audit=[r for r in strong if only_fav(r)]
    ordinary=[r for r in audit if not r["final"]]
    return dict(all=summarize(rows),strong=summarize(strong),
                strong_final=summarize(finals),strong_final_lock=split(finals,lambda r:str(r["lock"])),
                only_favorite_change=summarize(audit),
                final_change=summarize([r for r in audit if r["final"]]),
                earlier_change=summarize(ordinary),
                prior_strength_earlier=split(ordinary,lambda r:r["favorite"]["listed_vs_prior"]),
                prior_familiarity_earlier=split(ordinary,familiarity),
                all_confidences_earlier=split([r for r in rows if only_fav(r) and not r["final"]],familiarity),
                strength_all_confidences_earlier=split([r for r in rows if only_fav(r) and not r["final"]],
                                                      lambda r:r["favorite"]["listed_vs_prior"]),
                chart_90min=split(rows,lambda r:r["favorite"]["chart_vs_prior"]),
                chart_90min_strong=split(strong,lambda r:r["favorite"]["chart_vs_prior"]),
                consistency={side:sum(bool(r[side]["first_passer"]) and r[side]["first_passer"]!=r[side]["listed"]
                                      for r in rows) for side in ("favorite","opponent")})


def main():
    source=json.loads((ROOT/"public/status.json").read_text())["source_file"]
    schedule=read_csv(ROOT/"data/raw"/source)
    history=read_csv(ROOT/"data/runs/tuned-situational-2005-2026/predictions.csv")
    base=index(reconstruct_history(history)[0])
    plays=defaultdict(list)
    for path in sorted((ROOT/"data/archive/pbp").glob("play_by_play_*.parquet")):
        for key,v in load_plays(path):
            plays[key].append(v)
    snapshots,_=charts(ROOT)
    rows=rows_for_study(schedule,base,plays,snapshots)
    previous=index(json.loads((ROOT/"public/experiments/favorite-risk-v1/personnel-study.json").read_text())["rows"])
    check=[r for r in rows if r["season"]>=2019]
    if len(check)!=len(previous) or not check:
        raise ValueError("Missing comparisons")
    for r in check:
        prior=previous[r["game_id"]]
        for side in ("home","away"):
            fav=(side=="home")==(prior["prob_home"]>.5)
            if r["favorite" if fav else "opponent"]["changed"]!=prior[side+"_switch"]:
                raise ValueError("Mismatch versus previous study "+r["game_id"])
    periods={"earlier_2005_2018":[r for r in rows if r["season"]<2019],
             "history_2019_2025":[r for r in rows if 2019<=r["season"]<=2025],
             "chart_2025_2026":[r for r in rows if r["season"]>=2025],
             "replication_2026":[r for r in rows if r["season"]==2026]}
    report={k:review(v) for k,v in periods.items()}
    out=ROOT/OUT
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(dict(summary=report,rows=rows),allow_nan=False)+"\n")
    print("QB_CONTEXT_RESULT",json.dumps(report,allow_nan=False))


if __name__=="__main__":
    main()
