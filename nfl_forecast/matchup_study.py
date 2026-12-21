"""Research only: distinguish predictive pregame matchups from realized game mechanics."""
from __future__ import annotations

import json
import math
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path

from .favorite_audit import index, reconstruct_history, pick, dt
from .favorite_form import kickoff, read_csv, logit, metrics

ROOT=Path(__file__).resolve().parents[1]
OUT=Path("public/experiments/favorite-risk-v1/matchup-study.json")
FIELDS=("pass_epa","rush_epa","hit_or_sack_rate","turnover_rate","explosive_rate","success_rate")
# League-neutral early-season priors; fixed before evaluating the challenger.
PRIOR=(.03,-.05,.17,.025,.11,.44)
MODELS=("prob_home","pbp_logistic","hybrid_logistic","hybrid_tree")


def aggregate(path):
    import polars as pl
    frame=pl.scan_parquet(path)
    cols=set(frame.collect_schema().names())
    required={"game_id","posteam","defteam","season_type","play_type","down","epa",
              "yards_gained","sack","qb_hit","interception","fumble_lost"}
    if required-cols:
        raise ValueError(f"{path.name}: missing {required-cols}")
    p=pl.col("play_type")=="pass"
    r=pl.col("play_type")=="run"
    hit=(pl.col("sack").fill_null(0)>0)|(pl.col("qb_hit").fill_null(0)>0)
    to=(pl.col("interception").fill_null(0)>0)|(pl.col("fumble_lost").fill_null(0)>0)
    exp=(p&(pl.col("yards_gained")>=20))|(r&(pl.col("yards_gained")>=10))
    return (frame.filter((pl.col("season_type")=="REG")&(p|r)&
                         pl.col("down").is_between(1,4)&pl.col("epa").is_not_null()&
                         pl.col("posteam").is_not_null()&pl.col("defteam").is_not_null())
            .group_by("game_id","posteam","defteam")
            .agg(pl.col("epa").filter(p).mean().alias("pass_epa"),
                 pl.col("epa").filter(r).mean().alias("rush_epa"),
                 hit.filter(p).mean().alias("hit_or_sack_rate"),
                 to.mean().alias("turnover_rate"),exp.mean().alias("explosive_rate"),
                 (pl.col("epa")>0).mean().alias("success_rate"),
                 to.sum().alias("turnovers"),hit.filter(p).sum().alias("hit_or_sack_plays"),
                 p.sum().alias("pass_plays"),r.sum().alias("rush_plays"),
                 pl.len().alias("plays")).collect().to_dicts())


def profiles(schedule, pbp, base, current=()):
    """No target-round data. Set each historical cutoff to first kickoff -24h;
    current forecasts additionally respect their original recording times."""
    batches=defaultdict(list)
    schedules=index([r for r in schedule if r["game_type"]=="REG"])
    relevant=defaultdict(int)
    for r in [*base.values(),*current]:
        if r["game_id"] in schedules:
            g=schedules[r["game_id"]]
            year,week=int(g["season"]),int(g["week"])
            relevant[year]=max(relevant[year],week)
    for r in schedules.values():
        year,week=int(r["season"]),int(r["week"])
        if week<=relevant.get(year,0):
            batches[year,week].append((kickoff(r),r))
    if set(base)-set(schedules):
        raise ValueError("Historical predictions missing from schedule")
    current={r["game_id"]:r for r in current if r.get("outcome_home") in (0.,.5,1.)}
    memory=defaultdict(lambda:deque(maxlen=8))
    pending=[]
    last_year=None
    output=[]
    def profile(team):
        a=memory[team]
        # Opponent-adjusted residuals shrink toward zero; raw rates toward prior.
        return [sum(t[i] for t in a)/(len(a)+3) for i in range(len(FIELDS)*4)]
    for (year,week),batch in sorted(batches.items()):
        if year!=last_year:
            memory.clear(); pending=[]; last_year=year
        cutoff=min(t for t,_ in batch)-timedelta(hours=24)
        archived=[dt(current[r["game_id"]]["recorded_utc"]) for _,r in batch if r["game_id"] in current]
        if archived:
            cutoff=min(cutoff,min(archived))
        ready=sorted([x for x in pending if x[0]<=cutoff],key=lambda x:x[0])
        pending=[x for x in pending if x[0]>cutoff]
        for _,h,a,hv,av in ready:
            memory[h].append(hv);memory[a].append(av)
        for t,r in batch:
            gid=r["game_id"]; h=r["home_team"];a=r["away_team"]
            hp,ap=profile(h),profile(a)
            n=len(FIELDS)
            # raw O/D rates and opponent-adjusted O/D residual differences
            differences=[x-y for x,y in zip(hp,ap)]
            # pressure and turnover vulnerability x opposing tendency to force them
            cross=[(PRIOR[i]+hp[i])*(PRIOR[i]+ap[n+i])-
                   (PRIOR[i]+ap[i])*(PRIOR[i]+hp[n+i]) for i in (2,3)]
            row=base.get(gid) or current.get(gid)
            hm,am=pbp.get((gid,h)),pbp.get((gid,a))
            if row:
                y=float(row["outcome_home"])
                if r.get("home_score") not in (None,"") and r.get("away_score") not in (None,""):
                    hs,ass=float(r["home_score"]),float(r["away_score"])
                    if y!=(1. if hs>ass else 0. if hs<ass else .5):
                        raise ValueError(f"Outcome mismatch {gid}")
                p=float(row["prob_home"])
                observed=None
                if hm and am:
                    observed={k:hm[k]-am[k] for k in (*FIELDS,"turnovers","hit_or_sack_plays") if hm[k] is not None and am[k] is not None}
                output.append(dict(game_id=gid,season=year,week=week,home_team=h,away_team=a,
                    outcome_home=y,prob_home=p,features=differences+cross,
                    cutoff_utc=cutoff.isoformat(),prior_games=[len(memory[h]),len(memory[a])],
                    observed=observed))
            if not hm or not am or any(x[k] is None for x in (hm,am) for k in FIELDS):
                continue
            if r.get("home_score") in (None,"") or r.get("away_score") in (None,""):
                continue
            hv=[hm[k]-PRIOR[i] for i,k in enumerate(FIELDS)]
            av=[am[k]-PRIOR[i] for i,k in enumerate(FIELDS)]
            # Residualize the observed offense against the opponent's pregame allowed
            # profile, and allowed performance against opponent's pregame offense.
            ha=[hv[i]-ap[n+i] for i in range(n)]
            aa=[av[i]-hp[n+i] for i in range(n)]
            pending.append((t+timedelta(hours=12),h,a,hv+av+ha+aa,av+hv+aa+ha))
    if set(base)-{r["game_id"] for r in output}:
        raise ValueError("Missing historical feature rows")
    return output


def models(train,test):
    import numpy as np
    from scipy.optimize import minimize
    from scipy.special import expit
    from sklearn.ensemble import HistGradientBoostingClassifier
    x=np.array([r["features"] for r in train],dtype=float)
    xt=np.array([r["features"] for r in test],dtype=float)
    y=np.array([r["outcome_home"] for r in train],dtype=float)
    b=np.array([logit(r["prob_home"]) for r in train])
    bt=np.array([logit(r["prob_home"]) for r in test])
    mu=x.mean(axis=0); scale=x.std(axis=0)
    scale=np.where(scale>1e-8,scale,1.)
    x=(x-mu)/scale;xt=(xt-mu)/scale
    def logistic(x,xt):
        x=np.column_stack([np.ones(len(x)),x]);xt=np.column_stack([np.ones(len(xt)),xt])
        ridge=10.
        def objective(w):
            z=x@w
            return float(np.logaddexp(0.,z).sum()-y@z+ridge*(w@w)/2),x.T@(expit(z)-y)+ridge*w
        fit=minimize(objective,np.zeros(x.shape[1]),jac=True,method="L-BFGS-B")
        if not fit.success:
            raise ValueError(f"Optimizer failed: {fit.message}")
        return expit(xt@fit.x)
    a=logistic(x,xt)
    xb=np.column_stack([b,x]);xtb=np.column_stack([bt,xt])
    h=logistic(xb,xtb)
    # Tree loss has binary labels; exclude ties from training only.
    valid=y!=.5
    tree=HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=15,min_samples_leaf=40,
              learning_rate=.05,l2_regularization=10.,early_stopping=False,random_state=0)
    tree.fit(xb[valid],y[valid].astype(int))
    z=tree.predict_proba(xtb)[:,1]
    return [dict(r,pbp_logistic=float(u),hybrid_logistic=float(v),hybrid_tree=float(w))
            for r,u,v,w in zip(test,a,h,z)]


def annual(rows):
    byyear=defaultdict(list)
    for r in rows: byyear[r["season"]].append(r)
    train=[];out=[]
    for year,batch in sorted(byyear.items()):
        if len(train)>=1000:
            out.extend(models(train,batch))
        train.extend(batch)
    return out


def describe(rows):
    features=[f"{group}_{k}" for group in ("off","allowed","adj_off","adj_allowed") for k in FIELDS]+["pressure_cross","turnover_cross"]
    result={}
    for status in ("hit","miss"):
        subset=[r for r in rows if r["outcome_home"]!=.5 and pick(r["prob_home"]) is not None
                and (pick(r["prob_home"])==pick(r["outcome_home"]))==(status=="hit")]
        def sign(r): return 1 if r["prob_home"]>.5 else -1
        def avg(values): return sum(values)/len(values) if values else None
        observations={k:avg([sign(r)*r["observed"][k] for r in subset if r["observed"] and k in r["observed"]])
                      for k in (*FIELDS,"turnovers","hit_or_sack_plays")}
        before={k:avg([sign(r)*r["features"][i] for r in subset]) for i,k in enumerate(features)}
        flips={k:sum(pick(r[k])!=pick(r["prob_home"]) for r in subset) for k in MODELS[1:]}
        result[status]=dict(n=len(subset),n_pbp=sum(r["observed"] is not None for r in subset),
             mean_baseline_confidence=avg([max(r["prob_home"],1-r["prob_home"]) for r in subset]),
             pregame_favorite_minus_opponent=before,postgame_favorite_minus_opponent=observations,
             challenger_disagrees=flips)
    return result


def risk_ranking(rows):
    """Same cohort and same alert count: detect losses, not pick fewer games.
    The comparator alerts the lowest baseline confidence in each fixed cohort.
    The new candidate can warn against a favorite without reversing its pick.
    """
    output={}
    for lo,hi in ((.5,.6),(.6,.7),(.7,.8),(.8,1.00001),(.7,1.00001)):
        sample=[r for r in rows if r["outcome_home"]!=.5 and
                lo<=max(r["prob_home"],1-r["prob_home"])<hi and pick(r["prob_home"])]
        losses=sum(pick(r["prob_home"])!=pick(r["outcome_home"]) for r in sample)
        def aligned(r,k):
            return r[k] if r["prob_home"]>.5 else 1-r[k]
        methods={k:(lambda r,k=k:aligned(r,k)) for k in MODELS}
        # Discrepancy relative to baseline: lower means challenger is more skeptical.
        methods["pbp_disagreement"] = lambda r:aligned(r,"pbp_logistic")-aligned(r,"prob_home")
        methods["hybrid_disagreement"] = lambda r:aligned(r,"hybrid_logistic")-aligned(r,"prob_home")
        block=dict(n=len(sample),losses=losses,alerts={})
        for fraction in (.2,.3):
            n=math.ceil(fraction*len(sample))
            result={}
            for name,key in methods.items():
                flags=sorted(sample,key=lambda r:(key(r),r["game_id"]))[:n]
                flagged=sum(pick(r["prob_home"])!=pick(r["outcome_home"]) for r in flags)
                result[name]=dict(alerts=n,caught_losses=flagged,false_alarms=n-flagged,
                                  precision=flagged/n if n else None,
                                  recall=flagged/losses if losses else None,
                                  unflagged_loss_rate=(losses-flagged)/(len(sample)-n) if len(sample)>n else None)
            block["alerts"][str(fraction)]=result
        output[f"{lo:.1f}-{min(hi,1):.1f}"]=block
    return output


def evaluate(rows):
    result={"all":{k:metrics(rows,k) for k in MODELS},"confidence_bands":{},"own_threshold":{}}
    # Cohorts are fixed by the original baseline, not the challenger.
    for lo,hi in ((.5,.6),(.6,.7),(.7,.8),(.8,1.00001)):
        sample=[r for r in rows if lo<=max(r["prob_home"],1-r["prob_home"])<hi]
        result["confidence_bands"][f"{lo:.1f}-{min(hi,1):.1f}"]={
            "metrics":{k:metrics(sample,k) for k in MODELS},"diagnostics":describe(sample)}
    for t in (.7,.8,.85):
        result["own_threshold"][str(t)]={k:metrics([r for r in rows if max(r[k],1-r[k])>=t],k) for k in MODELS}
    return result


def main():
    root=ROOT
    status=json.loads((root/"public/status.json").read_text())
    schedule=read_csv(root/"data/raw"/status["source_file"])
    path=sorted((root/"data/runs").glob("tuned-situational-2005-*/predictions.csv"))[-1]
    baseline,_=reconstruct_history(read_csv(path))
    current=json.loads((root/"public/experiments/favorite-risk-v1/report.json").read_text())["games"]
    pbp={}
    files=sorted((root/"data/archive/pbp").glob("play_by_play_*.parquet"))
    if not files: raise ValueError("No PBP parquet files")
    for f in files:
        for r in aggregate(f):
            key=(r["game_id"],r["posteam"])
            if key in pbp: raise ValueError(f"Duplicate PBP team/game {key}")
            pbp[key]=r
    rows=profiles(schedule,pbp,index(baseline),current)
    predictions=annual(rows)
    holdout=[r for r in predictions if 2019<=r["season"]<=2025]
    recent=[r for r in predictions if r["season"]==2026]
    assert set(r["season"] for r in holdout)==set(range(2019,2026))
    if sum(r["observed"] is not None for r in holdout)<.99*len(holdout):
        raise ValueError("Historical PBP coverage below 99%; inspect data")
    report=dict(experiment="pbp-matchup-study-v1",status="exploratory_not_for_production",
        historical_rows=len(baseline),pbp_files=[f.name for f in files],
        training="yearly expanding, earlier seasons only; fixed ridge=10 and fixed tree settings",
        cutoff="earlier rounds only, kickoff+12h <= first kickoff of target round -24h; archived 2026 uses earlier of that and original recording time",
        limitations=["revised historical PBP, not immutable contemporaneous snapshots",
                     "holdout years previously inspected, genuine prospective evaluation needed",
                     "hit-or-sack proxy not full pressure; turnovers only scrimmage plays",
                     "no player availability, market odds or special teams; descriptive postgame stats not predictive inputs"],
        history_2019_2025=evaluate(holdout),historical_diagnostics=describe(holdout),
        historical_risk_ranking=risk_ranking(holdout),
        historical_by_year={str(y):{k:metrics([r for r in holdout if r["season"]==y],k) for k in MODELS} for y in range(2019,2026)},
        current=evaluate(recent),current_diagnostics=describe(recent),current_games=recent)
    out=root/OUT;out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    # Compact machine-readable digest for verifying runner results.
    digest={k:report[k] for k in ("historical_rows","pbp_files","historical_diagnostics","historical_by_year","current_diagnostics","current_games")}
    digest["history_2019_2025"]={k:report["history_2019_2025"][k] for k in ("all","own_threshold")}
    digest["bands"]={k:{m:{"metrics":v["metrics"][m]} for m in MODELS}|{"diagnostics":{s:{"n":d["n"],"n_pbp":d["n_pbp"],"challenger_disagrees":d["challenger_disagrees"]} for s,d in v["diagnostics"].items()}} for k,v in report["history_2019_2025"]["confidence_bands"].items()}
    digest["current"]=report["current"]["all"]
    print("MATCHUP_STUDY_RESULT",json.dumps(digest,separators=(",",":"),allow_nan=False))
    print("MATCHUP_RISK_RESULT",json.dumps({"ranking":report["historical_risk_ranking"],"matched_band_signals":{k:v["diagnostics"] for k,v in report["history_2019_2025"]["confidence_bands"].items()}},separators=(",",":"),allow_nan=False))


if __name__=="__main__":
    main()
