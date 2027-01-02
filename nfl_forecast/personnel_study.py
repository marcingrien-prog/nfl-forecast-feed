"""Chronological NFL personnel study. No public forecast or application changes."""
from collections import defaultdict, deque
from datetime import timedelta
import hashlib
import json
import math
from pathlib import Path

from .favorite_audit import index, pick, reconstruct_history
from .favorite_form import kickoff, read_csv, metrics, fit_predict
from .personnel_inputs import club, inputs
from .personnel_charts import charts, audit
from .matchup_study import aggregate, profiles, annual as matchup_annual

ROOT = Path(__file__).resolve().parents[1]
OUT = Path("public/experiments/favorite-risk-v1/personnel-study.json")
MODELS = ("prob_home","qb","line","combined","pbp_logistic","hybrid_logistic")
WINDOW = 6


def qb_features(history, ngs):
    # The latest eligible prior starter is the only QB identity used for the forecast.
    previous = history[-1]["qb"] if history else None
    samples = list(ngs.get(previous, [])) if previous else []
    weight = sum(s[0] for s in samples)
    cpoe = sum(n*c for n,c,_ in samples)/(weight+100)
    time = sum(n*(t-2.7) for n,_,t in samples)/(weight+100)
    names = [e["qb"] for e in history if e["qb"]]
    turn = sum(a!=b for a,b in zip(names,names[1:]))/(len(names)+2)
    return [cpoe,time,weight/(weight+100),turn], previous


def protection(history):
    prior = list(history)
    pairs = [(a["line"],b["line"]) for a,b in zip(prior,prior[1:]) if a["line"] and b["line"]]
    lost = sum(5-len(set(a)&set(b)) for a,b in pairs)/(len(pairs)+2)
    def rate(k):
        rows = [r[k] for r in prior if r[k] is not None]
        return sum(h-.17*p for h,p in rows)/(80+sum(p for _,p in rows))
    return [lost,rate("off"),rate("def")], len(pairs)


def create_rows(schedule, baseline, ngs, lines, contacts):
    """Lag new sources by 48h after kickoff, use only earlier weeks.

    The target week's listed starters are retained only for an ex-post diagnostic.
    Features and predictions are built without them. Reset team state each season.
    """
    weeks=defaultdict(list)
    for s in schedule:
        year,w=int(s["season"]),int(s["week"])
        if (s["game_type"]=="REG" and 2016<=year<=2026 and s["game_id"] in baseline
                and (year<2026 or w<=14)):
            weeks[year,w].append((kickoff(s),s))
    out=[]
    player=defaultdict(lambda:deque(maxlen=8))
    memory=defaultdict(lambda:deque(maxlen=WINDOW))
    pending=[]
    last_year=None
    for (year,w),batch in sorted(weeks.items()):
        cutoff = min(t for t,_ in batch)-timedelta(hours=24)
        if year!=last_year:
            memory.clear()
            last_year=year
        ready=sorted([e for e in pending if e[0]<=cutoff],key=lambda e:(e[0],e[2]))
        pending=[e for e in pending if e[0]>cutoff]
        for _,season,team,rec,stats in ready:
            if rec["qb"] and stats:
                player[rec["qb"]].append(stats)
            if season==year:
                memory[team].append(rec)
        for t,g in sorted(batch,key=lambda z:z[1]["game_id"]):
            gid=g["game_id"]
            base=baseline[gid]
            home,away=club(g["home_team"]),club(g["away_team"])
            qh,hprev=qb_features(memory[home],player)
            qa,aprev=qb_features(memory[away],player)
            oh,nh=protection(memory[home])
            oa,na=protection(memory[away])
            qb=[h-a for h,a in zip(qh,qa)]
            ol=[h-a for h,a in zip(oh,oa)]
            ol.append(oh[1]*oa[2]-oa[1]*oh[2])
            cross=[qh[1]*oa[2]-qa[1]*oh[2]]
            y=float(base["outcome_home"])
            margin=float(g["home_score"])-float(g["away_score"])
            if y!=(1. if margin>0 else 0. if margin<0 else .5):
                raise ValueError(f"Outcome mismatch {gid}")
            if year!=int(base["season"]):
                raise ValueError(f"Wrong season {gid}")
            row=dict(game_id=gid,season=year,week=w,prob_home=base["prob_home"],outcome_home=y,
                     cutoff=cutoff.isoformat(),qb_x=qb,line_x=ol,combined_x=qb+ol+cross,
                     qb_both=bool(qh[2] and qa[2]),line_both=bool(nh and na))
            # Actual starters are beyond the cutoff. Used only after the row is built.
            for side,team,opp,prev in (("home",home,away,hprev),("away",away,home,aprev)):
                row[side+"_previous"]=prev
                actual=g.get(side+"_qb_id")
                row[side+"_switch"]=bool(actual!=prev) if actual and prev else None
                rec=dict(qb=actual,line=lines.get((gid,team)),
                         off=contacts.get((gid,team)), **{"def":contacts.get((gid,opp))})
                pending.append((t+timedelta(hours=48),year,team,rec,ngs.get((year,w,actual))))
            out.append(row)
    return out


def train_seasons(rows):
    by_year=defaultdict(list)
    for row in rows:
        by_year[row["season"]].append(row)
    history=[]
    predicted=[]
    for year,batch in sorted(by_year.items()):
        if year>=2019:
            if len(history)<700:
                raise ValueError("Too few prior games")
            forecasts=[dict(row) for row in batch]
            for key in ("qb","line","combined"):
                # Ridge logistic correction with baseline log odds as a fixed offset.
                def design(r):
                    return {"features":r[key+"_x"],"prob_home":r["prob_home"],"outcome_home":r["outcome_home"]}
                probs,_=fit_predict([design(r) for r in history],[design(r) for r in batch],
                                    len(batch[0][key+"_x"]))
                for r,p in zip(forecasts,probs):
                    r[key]=p
            predicted.extend(forecasts)
        history.extend(batch)
    return predicted


def correct(r,key):
    return pick(r[key])==pick(r["outcome_home"])


def favored(r,key):
    return r[key] if r["prob_home"]>.5 else 1-r[key]


def paired(rows,key):
    settled=[r for r in rows if r["outcome_home"]!=.5 and pick(r["prob_home"]) and pick(r[key])]
    fixed=sum(not correct(r,"prob_home") and correct(r,key) for r in settled)
    spoiled=sum(correct(r,"prob_home") and not correct(r,key) for r in settled)
    return dict(fixed=fixed,spoiled=spoiled,net=fixed-spoiled)


def warnings(rows, key, weekly):
    # Select before looking at outcomes. For a live-usable comparison rank within week.
    groups=defaultdict(list)
    for r in rows:
        groups[(r["season"],r["week"]) if weekly else "all"].append(r)
    flagged=[]
    for games in groups.values():
        budget=int(len(games)*.2+.5) if weekly else math.ceil(.2*len(games))
        flagged.extend(sorted(games,key=lambda r:(favored(r,key),r["game_id"]))[:budget])
    dec=[r for r in flagged if r["outcome_home"]!=.5]
    false=sum(correct(r,"prob_home") for r in dec)
    return dict(n=len(flagged),caught=len(dec)-false,false_alarms=false,ties=len(flagged)-len(dec))


def compare(rows):
    strong=[r for r in rows if favored(r,"prob_home")>=.70]
    result={}
    for k in MODELS:
        result[k]=dict(all=metrics(rows,k),changes=paired(rows,k),
                       strong=metrics(strong,k),strong_changes=paired(strong,k),
                       week_alerts=warnings(strong,k,True),pooled_alerts=warnings(strong,k,False))
    return result


def observed_changes(rows):
    """Diagnostic, not a feature. Split by actual switch of the favorite / opponent."""
    groups=defaultdict(list)
    for r in rows:
        if r["outcome_home"]==.5 or not pick(r["prob_home"]):
            continue
        a,b=("home","away") if r["prob_home"]>.5 else ("away","home")
        x,y=r[a+"_switch"],r[b+"_switch"]
        name=("unknown" if x is None or y is None else "both" if x and y else
              "favorite" if x else "opponent" if y else "neither")
        groups[name].append(r)
    return {k:dict(n=len(v),losses=sum(not correct(r,"prob_home") for r in v),
                   expected_losses=sum(1-favored(r,"prob_home") for r in v)) for k,v in groups.items()}


def uncertainty(rows):
    """Paired weekly block bootstrap. Conditional on trained candidate predictions."""
    import numpy as np
    weeks=defaultdict(list)
    for r in rows:
        if r["outcome_home"]!=.5:
            weeks[r["season"],r["week"]].append(r)
    sizes=np.array([len(games) for games in weeks.values()])
    ids=np.random.default_rng(20261221).integers(0,len(sizes),size=(5000,len(sizes)))
    out={}
    for key in MODELS[1:]:
        net=np.array([paired(games,key)["net"] for games in weeks.values()])
        boot=100*net[ids].sum(axis=1)/sizes[ids].sum(axis=1)
        out[key]=[float(x) for x in np.quantile(boot,[.025,.975])]
    return out


def report(rows):
    strong=[r for r in rows if favored(r,"prob_home")>=.70]
    return dict(models=compare(rows),accuracy_delta_pp_week_bootstrap_95=uncertainty(rows),observed_qb_change=observed_changes(rows),
                strong_observed_qb_change=observed_changes(strong),
                coverage=dict(n=len(rows),with_both_ngs=sum(r["qb_both"] for r in rows),
                              with_both_lines=sum(r["line_both"] for r in rows)))


def main():
    status=json.loads((ROOT/"public/status.json").read_text())
    source=ROOT/"data/raw"/status["source_file"]
    path=ROOT/"data/runs/tuned-situational-2005-2026/predictions.csv"
    schedule=read_csv(source)
    raw=read_csv(path)
    base,_=reconstruct_history(raw)
    base=index([r for r in base if (r["season"]<2026 or int(r["game_id"].split("_")[1])<=14)])
    ngs,lines=inputs()
    pbp={}
    for f in sorted((ROOT/"data/archive/pbp").glob("play_by_play_*.parquet")):
        for record in aggregate(f):
            key=(record["game_id"],record["posteam"])
            if key in pbp: raise ValueError("Duplicate play summary")
            pbp[key]=record
    contacts={(g,club(t)):(v["hit_or_sack_plays"],v["pass_plays"]) for (g,t),v in pbp.items()}
    roster=create_rows(schedule,base,ngs,lines,contacts)
    preds=train_seasons(roster)
    original=index(matchup_annual(profiles(schedule,pbp,base)))
    for r in preds:
        m=original[r["game_id"]]
        if m["prob_home"]!=r["prob_home"] or m["outcome_home"]!=r["outcome_home"]:
            raise ValueError("Unpaired comparator")
        for key in ("pbp_logistic","hybrid_logistic"):
            r[key]=m[key]
    hist=[r for r in preds if 2019<=r["season"]<=2025]
    extra=[r for r in preds if r["season"]==2026]
    if len(hist)!=1871 or set(r["week"] for r in extra)!=set(range(1,15)):
        raise ValueError(f"Wrong test periods {len(hist)}, {len(extra)}")
    if len(preds)!=len([r for r in base.values() if r["season"]>=2019]):
        raise ValueError("Missing predictions")
    results=dict(history=report(hist),replication=report(extra))
    snapshots,chart_hashes=charts(ROOT)
    results["chart_diagnostics"]={str(y):audit([r for r in preds if r["season"]==y],schedule,snapshots)
                                  for y in (2025,2026)}
    results["final_week_check"]={}
    for final in (False, True):
        sample=[r for r in hist if (r["week"]==(17 if r["season"]<=2020 else 18))==final]
        results["final_week_check"]["last" if final else "earlier"]={
            "all":observed_changes(sample),
            "strong":observed_changes([r for r in sample if favored(r,"prob_home")>=.70])}
    results["annual"]={str(y):{k:dict(changes=v["changes"],alerts=v["week_alerts"])
                                for k,v in compare([r for r in preds if r["season"]==y]).items()}
                        for y in range(2019,2027)}
    results["provenance"]=dict(source=source.name,chart_hashes=chart_hashes,
        schedule_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        predictions_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        personnel_files={a["name"]:a["sha256"] for a in json.loads((ROOT/"data/archive/personnel-manifest.json").read_text())},
        play_files={a["name"]:a["sha256"] for a in json.loads((ROOT/"data/archive/manifest.json").read_text())["assets"] if a.get("sha256")})
    results["protocol"]={"periods":["2019-2025","2026 W01-W14"],"train":"2016 up to prior season for personnel, fixed ridge 10, baseline offset",
        "scope":"revised public data reconstruction, archived personal app predictions unavailable",
        "new_inputs":"prior rounds, kickoff +48h <= first kickoff -24h; actual starters only used for retrospective switch diagnostic or in later-game history",
        "sources":"nflverse schedules, play-by-play, NFL Next Gen Stats weekly passing, Pro Football Reference snap counts",
        "missing":"neutral QB values when no eligible prior starter, line continuity zero when unavailable; coverage reported",
        "alerts":"fixed baseline >=70%, rank adverse forecast for favorite, weekly nearest 20% including ties before scoring; pooled descriptive only"}
    out=ROOT/OUT
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(dict(results,rows=preds),indent=2,allow_nan=False)+"\n")
    for section,value in results.items():
        print("PERSONNEL_RESULT",section,json.dumps(value,separators=(",",":"),allow_nan=False))


if __name__=="__main__":
    main()
