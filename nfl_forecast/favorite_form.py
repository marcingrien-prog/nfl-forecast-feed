"""Exploratory challenger: recent scoring residuals and annual probability calibration.

All residuals come from chronologically earlier, settled games in the same season.
Uses annual OOS point predictions from the existing backtest, not final scores
as inputs to the game whose forecast is being scored. No production changes.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .favorite_audit import index, reconstruct_history, probability, pick, wilson_lower

ROOT = Path(__file__).resolve().parents[1]
EASTERN = ZoneInfo("America/New_York")
OUT = Path("public/experiments/favorite-risk-v1/form-challenger.json")


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def kickoff(row):
    return datetime.strptime(row["gameday"]+" "+row["gametime"],"%Y-%m-%d %H:%M").replace(
        tzinfo=EASTERN).astimezone(timezone.utc)


def logit(p):
    p=min(1-1e-8,max(1e-8,probability(p)))
    return math.log(p/(1-p))


def make_features(history,schedule):
    base_rows,_=reconstruct_history(history)
    base=index(base_rows)
    games=index(history)
    schedule=index([r for r in schedule if r["game_type"]=="REG"])
    rounds=defaultdict(list)
    for gid,g in games.items():
        s=schedule.get(gid)
        if not s:
            raise ValueError(f"Missing schedule {gid}")
        if (int(s["season"]),int(s["week"]))!=(int(g["season"]),int(g["week"])):
            raise ValueError(f"Round mismatch {gid}")
        if any(float(g[k])!=float(s[k]) for k in ("home_score","away_score")):
            raise ValueError(f"Score mismatch {gid}")
        y=float(g["outcome_home"])
        expected=1. if float(s["home_score"])>float(s["away_score"]) else (
            0. if float(s["home_score"])<float(s["away_score"]) else .5)
        if y!=expected:
            raise ValueError(f"Outcome mismatch {gid}")
        rounds[int(g["season"]),int(g["week"])].append((kickoff(s),g,s))
    pending=[]
    team=defaultdict(lambda:deque(maxlen=5))
    period=None
    records=[]
    for (season,week),batch in sorted(rounds.items()):
        if season!=period:
            team.clear()
            pending=[]
            period=season
        cutoff=min(r[0] for r in batch)-timedelta(hours=24)
        ready=sorted([r for r in pending if r[0]<=cutoff],key=lambda r:r[0])
        pending=[r for r in pending if r[0]>cutoff]
        for _,h,a,ho,ao in ready:
            team[h].append(ho)
            team[a].append(ao)
        for time,g,s in batch:
            gid=g["game_id"]
            h,a=s["home_team"],s["away_team"]
            def form(t):
                values=team[t]
                # Shrink early-season/little-sample residuals toward zero.
                return tuple(sum(r[i] for r in values)/(len(values)+3) for i in range(2))
            ho,hd=form(h)
            ao,ad=form(a)
            p=base[gid]["prob_home"]
            records.append(dict(game_id=gid,season=season,week=week,
                prob_home=p,outcome_home=float(g["outcome_home"]),
                cutoff_utc=cutoff.isoformat(),features=[logit(p),ho-ao,hd-ad],
                previous_games=[len(team[h]),len(team[a])]))
            hp,ap=float(g["home_pred"]),float(g["away_pred"])
            ys,ya=float(g["home_score"]),float(g["away_score"])
            # Positive defense residual = conceded fewer points than expected.
            pending.append((time+timedelta(hours=12),h,a,(ys-hp,ap-ya),(ya-ap,hp-ys)))
    return records


def fit_predict(train,test,columns):
    import numpy as np
    from scipy.optimize import minimize
    from scipy.special import expit
    x=np.array([r["features"][:columns] for r in train],dtype=float)
    y=np.array([r["outcome_home"] for r in train],dtype=float)
    xt=np.array([r["features"][:columns] for r in test],dtype=float)
    mu=x.mean(axis=0)
    scale=x.std(axis=0)
    scale=np.where(scale>1e-8,scale,1.)
    x=np.column_stack([np.ones(len(x)),(x-mu)/scale])
    xt=np.column_stack([np.ones(len(xt)),(xt-mu)/scale])
    base=np.array([logit(r["prob_home"]) for r in train])
    bt=np.array([logit(r["prob_home"]) for r in test])
    ridge=10. # fixed in advance; no tuning on evaluation years
    def objective(w):
        logits=base+x@w
        residual=expit(logits)-y
        loss=np.logaddexp(0.,logits).sum()-y@logits+ridge*(w@w)/2
        return float(loss),x.T@residual+ridge*w
    fit=minimize(objective,np.zeros(x.shape[1]),jac=True,method="L-BFGS-B")
    if not fit.success:
        raise ValueError(f"Optimizer failed: {fit.message}")
    return expit(bt+xt@fit.x).tolist(),fit.x.tolist()


def annual(records):
    by_year=defaultdict(list)
    for r in records:
        by_year[r["season"]].append(r)
    train=[]
    predictions=[]
    for year,batch in sorted(by_year.items()):
        # Require substantial prior OOS data before training a candidate.
        if len(train)>=1000:
            pc,wc=fit_predict(train,batch,1)
            pf,wf=fit_predict(train,batch,3)
            for row,a,b in zip(batch,pc,pf):
                predictions.append(dict(row,calibrated=a,form=b))
        train.extend(batch)
    return predictions


def metrics(rows,key):
    n=len(rows)
    hits=ties=no_pick=0
    brier=logloss=0.
    for r in rows:
        p=probability(r[key])
        y=r["outcome_home"]
        brier+=(p-y)**2
        q=min(1-1e-12,max(1e-12,p))
        logloss-=y*math.log(q)+(1-y)*math.log(1-q)
        if y==.5: ties+=1
        elif pick(p) is None: no_pick+=1
        elif pick(p)==pick(y):hits+=1
    decided=n-ties-no_pick
    return dict(games=n,hits=hits,losses=decided-hits,ties=ties,no_pick=no_pick,
                accuracy=hits/decided if decided else None,
                win_rate=hits/n if n else None,brier=brier/n if n else None,
                log_loss=logloss/n if n else None,
                wilson_lower=wilson_lower(hits,n))


def evaluate(rows):
    models=("prob_home","calibrated","form")
    result={"all":{k:metrics(rows,k) for k in models},
            "same_baseline_subset":{}, "own_threshold":{}}
    for cutoff in (.65,.7,.75,.8,.85):
        same=[r for r in rows if max(r["prob_home"],1-r["prob_home"])>=cutoff]
        result["same_baseline_subset"][str(cutoff)]={k:metrics(same,k) for k in models}
        result["own_threshold"][str(cutoff)]={}
        for k in models:
            selected=[r for r in rows if max(r[k],1-r[k])>=cutoff]
            result["own_threshold"][str(cutoff)][k]=dict(metrics(selected,k),
                coverage=len(selected)/len(rows) if rows else None)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT)
    args=parser.parse_args()
    root=args.root
    status=json.loads((root/"public/status.json").read_text())
    source=root/"data/raw"/status["source_file"]
    path=sorted((root/"data/runs").glob("tuned-situational-2005-*/predictions.csv"))[-1]
    records=make_features(read_csv(path),read_csv(source))
    preds=annual(records)
    holdout=[r for r in preds if 2019<=r["season"]<=2025]
    dev=[r for r in preds if r["season"]<=2018]
    assert set(r["season"] for r in holdout)==set(range(2019,2026))
    report=dict(schema_version=1,experiment="favorite-recent-form-v1",
        status="exploratory_not_for_production",training="expanding prior seasons only",
        feature_cutoff="previous weeks, kickoff+12h <= 24h before first kickoff in target round",
        history_rows=len(records),development=evaluate(dev),holdout_2019_2025=evaluate(holdout),
        source_schedule=status["source_file"],source_history=path.parent.name,
        by_year={str(y):evaluate([r for r in holdout if r["season"]==y]) for y in range(2019,2026)})
    out=root/OUT
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("FORM_CHALLENGER_RESULT_BEGIN")
    print(json.dumps({"history_rows":len(records),"holdout":report["holdout_2019_2025"]}))
    print("FORM_CHALLENGER_RESULT_END")


if __name__=="__main__":
    main()
