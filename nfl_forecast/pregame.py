"""Three pre-kickoff snapshots. Append once, keep the production pick separate."""
import csv
import hashlib
import io
import json
import math
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

from . import inactive_news

ROOT=Path(__file__).resolve().parents[1]
ASSETS='https://github.com/nflverse/nflverse-data/releases/download'
ROLES=('QB','LT','LG','C','RG','RT')
STAGES=('opening','day','official')

def dt(s):
    v=datetime.fromisoformat(s.replace('Z','+00:00'))
    if v.tzinfo is None:raise ValueError('UTC offset required')
    return v.astimezone(timezone.utc)

def now():
    return datetime.now(timezone.utc)

def dump(path,value):
    raw=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    tmp=path.with_suffix('.tmp')
    tmp.write_text(raw,encoding='utf8')
    tmp.replace(path)

def asset(path):
    with urlopen(Request(ASSETS+'/'+path,headers={'User-Agent':'NFLForecastLab/1.0'}),timeout=30) as f:
        raw=f.read(32000001)
    if len(raw)>32000000:raise ValueError('Asset exceeds size limit')
    return raw

def kickoff(g):
    from .kickoff import kickoff_utc
    return dt(kickoff_utc(g))

def chart(raw,when):
    import polars as pl
    fields=['dt','team','pos_abb','pos_rank','gsis_id','player_name']
    frame=pl.read_parquet(io.BytesIO(raw),columns=fields).filter(
        pl.col('pos_abb').is_in(ROLES)&(pl.col('pos_rank')==1))
    by=defaultdict(lambda:defaultdict(lambda:defaultdict(set)))
    for stamp,t,k,_,pid,name in frame.iter_rows():
        at=dt(stamp)
        if when-timedelta(days=7)<=at<=when:
            by[t][at][k].add((pid,name))
    result={}
    for t,records in by.items():
        last=max(records)
        slots={}
        for k,options in records[last].items():
            if len(options)==1:
                pid,name=next(iter(options))
                if pid and name:slots[k]=dict(id=pid,name=name)
        if slots:result[t]=dict(at=last.isoformat(),slots=slots)
    return result

def stage(kick,when):
    seconds=(kick-when).total_seconds()
    if seconds<=0:return None
    if seconds<=90*60:return 'official'
    if 20*3600<=seconds<=24*3600:return 'day'
    if seconds>24*3600:return 'opening'
    return None

def projected(base,ratings,rosters):
    # Frozen shadow model effects. A missing side means no model output.
    if not ratings or not 0<base<1:return None
    values=[]
    for side in ('home','away'):
        pid=rosters.get(side,{}).get('slots',{}).get('QB',{}).get('id')
        effect=ratings.get(side,{}).get(pid)
        if effect is None or not math.isfinite(effect):return None
        values.append(effect)
    return 1/(1+math.exp(-(math.log(base/(1-base))+values[0]-values[1])))

def changes(old,new):
    result=[]
    for side in ('away','home'):
        a=old.get(side,{}).get('slots',{})
        b=new.get(side,{}).get('slots',{})
        for pos in ROLES:
            if pos in a and pos in b and a[pos]['id']!=b[pos]['id']:
                result.append(dict(side=side,role=pos,before=a[pos]['name'],after=b[pos]['name']))
    return result

def record(log,g,kick,when,charts,source_sha,chart_sha,official=None):
    key=stage(kick,when)
    gid=g['game_id']
    if key is None or not 0<=float(g['prob_home'])<=1:return
    current=log.get(gid,[])
    if current and (current[-1]['kickoff_utc']!=kick.isoformat() or
                    STAGES.index(current[-1]['stage'])>=STAGES.index(key)):return
    if key=='official' and not official:return
    if key=='day' and any('QB' not in charts.get(g[s+'_team'],{}).get('slots',{}) for s in ('home','away')):return
    rosters={s:charts[g[s+'_team']] for s in ('away','home') if g[s+'_team'] in charts}
    if any(dt(r['at'])>when for r in rosters.values()):raise ValueError('Future chart')
    base=float(g['prob_home'])
    entry=dict(stage=key,recorded_utc=when.isoformat(),kickoff_utc=kick.isoformat(),
               source_sha256=source_sha,chart_sha256=chart_sha,prob_home=base,
               home_points=g['home_points'],away_points=g['away_points'],
               rosters=rosters,changes=changes(current[-1]['rosters'],rosters) if current else [])
    if official:
        if key!='official' or dt(official['published_utc'])>when:raise ValueError('Invalid inactive report')
        entry['official']={k:official[k] for k in ('url','published_utc','counts','sha256')}
        if set(official['counts'])!={g['away_team'],g['home_team']}:raise ValueError('Missing club')
        # An inactive listed QB cannot be treated as an active starter.
        entry['inactive_roles']=[]
        for side,chart_row in rosters.items():
            items=official['entries'][g[side+'_team']]
            for role,player in chart_row['slots'].items():
                if any(x.split(' ',1)[-1].split(' (')[0].casefold()==player['name'].casefold() for x in items):
                    entry['inactive_roles'].append(dict(side=side,role=role,name=player['name']))
    scenario=projected(base,g.get('intel_qb_effects'),rosters)
    if scenario is not None and not any(r['role']=='QB' for r in entry.get('inactive_roles',[])):
        entry['scenario_home']=scenario
    log.setdefault(gid,[]).append(entry)

def public_entry(r):
    obj={k:v for k,v in r.items() if k not in ('rosters','source_sha256','chart_sha256')}
    obj['qb']={s:c['slots']['QB']['name'] for s,c in r['rosters'].items() if 'QB' in c['slots']}
    return obj

def settle(log,schedule,when):
    games=[]
    for i,entries in log.items():
        g=schedule.get(i)
        if not g or not g['away_score'] or not g['home_score'] or not g['gametime']:continue
        kick=kickoff(g)
        if when<kick+timedelta(hours=12):continue
        diff=int(g['home_score'])-int(g['away_score'])
        for r in entries:
            if dt(r['kickoff_utc'])!=kick or dt(r['recorded_utc'])>=kick:continue
            for key in ('prob_home','scenario_home'):
                if key not in r:continue
                p=r[key]
                outcome=.5 if not diff else int(diff>0)
                status='tie' if not diff else 'no_pick' if p==.5 else 'hit' if (p-.5)*diff>0 else 'miss'
                games.append(dict(game_id=i,stage=r['stage'],model=key,status=status,brier=(p-outcome)**2))
    totals=[]
    for s in STAGES:
        for key in ('prob_home','scenario_home'):
            sub=[r for r in games if r['stage']==s and r['model']==key]
            if sub:totals.append(dict(stage=s,model=key,n=len(sub),hits=sum(r['status']=='hit' for r in sub),
                                      decided=sum(r['status'] in ('hit','miss') for r in sub),
                                      brier=sum(r['brier'] for r in sub)/len(sub)))
    paired=[]
    for stage_name in ('day','official'):
        for model in ('prob_home','scenario_home'):
            base={r['game_id']:r for r in games if r['stage']=='opening' and r['model']=='prob_home'}
            latest=[r for r in games if r['stage']==stage_name and r['model']==model and r['game_id'] in base]
            if not latest:continue
            paired.append(dict(stage=stage_name,model=model,n=len(latest),
                initial_hits=sum(base[r['game_id']]['status']=='hit' for r in latest),
                later_hits=sum(r['status']=='hit' for r in latest),
                delta_brier=sum(r['brier']-base[r['game_id']]['brier'] for r in latest)/len(latest)))
    return dict(results=games,summary=totals,paired=paired)

def prepare_scenarios(payload,source,root):
    """Reuse the existing shadow fit. Do not retrain during a late refresh."""
    from . import shadow_qb,shadow_qb_scenarios
    year,week=payload['season'],payload['week']
    if year<2025:return
    path=shadow_qb_scenarios.get_chart(root,year,download=True)
    import polars as pl
    at=now()
    lookup=pl.read_parquet(path,columns=['team','pos_abb','gsis_id','dt']).filter(
        (pl.col('pos_abb')=='QB') & pl.col('gsis_id').is_not_null())
    by=defaultdict(set)
    for t,_,pid,date in lookup.iter_rows():
        if at-timedelta(days=14)<=dt(date)<=at:by[t].add(pid)
    features,ratings=shadow_qb._features(root,source,year,week,at)
    run=root/'data'/'runs'/f'tuned-situational-2005-{year-1}'/'predictions.csv'
    with run.open(encoding='utf-8-sig',newline='') as f:history=list(csv.DictReader(f))
    if any(int(r['season'])>=year for r in history):raise ValueError('History includes target season')
    beta=shadow_qb._fit(history,features) if ratings else None
    if beta is None:return
    for g in payload['games']:
        effects={}
        for side in ('home','away'):
            t=g[side+'_team']
            effects[side]={}
            for pid in sorted(by[t]):
                delta,known=ratings.effect(t,pid)
                if known:effects[side][pid]=float(beta*delta)
        g['intel_qb_effects']=effects

def main():
    public=ROOT/'public'
    feed=public/'forecast.json'
    data=json.loads(feed.read_text(encoding='utf-8-sig'))
    if not data.get('games'):return
    folder=public/'intel'
    folder.mkdir(exist_ok=True)
    file=folder/'archive.json'
    log=json.loads(file.read_text(encoding='utf8')) if file.exists() else {}
    raw=asset('schedules/games.csv')
    schedule={r['game_id']:r for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))}
    pending=[]
    for g in data['games']:
        i=g['game_id']
        s=schedule.get(i)
        if not s or s['game_type']!='REG' or s['home_score'] or s['away_score']:continue
        if any(s[k]!=g[k] for k in ('home_team','away_team')):continue
        if not s['gametime']:continue
        kick=kickoff(s)
        if g.get('kickoff_utc') and dt(g['kickoff_utc'])!=kick:continue
        k=stage(kick,now())
        if k and not any(e['stage']==k for e in log.get(i,[])):pending.append((g,kick,k))
    charts,sha,articles={},None,[]
    if pending:
        try:
            chart_bytes=asset('depth_charts/depth_charts_'+str(int(data['season']))+'.parquet')
            charts=chart(chart_bytes,now())
            sha=hashlib.sha256(chart_bytes).hexdigest()
        except Exception as exc:print('Depth chart unavailable:',type(exc).__name__)
        if any(k=='official' for _,_,k in pending):
            try:articles=list(inactive_news.articles())
            except (OSError,ValueError) as exc:print('NFL news unavailable:',type(exc).__name__)
    for g,kick,k in pending:
        time=now()
        if stage(kick,time)!=k or dt(data['source_retrieved_utc'])>time:continue
        report=None
        if k=='official':
            for url,html in articles:
                try:report=inactive_news.parse(html,url,g,kick,time)
                except (KeyError,ValueError):continue
                if report:break
        record(log,g,kick,time,charts,data['source_sha256'],sha,report)
    for g in data['games']:
        i=g['game_id']
        g.pop('intel_history',None)
        if i in log and g.get('kickoff_utc') and dt(g['kickoff_utc'])==dt(log[i][-1]['kickoff_utc']):
            g['intel_history']=[public_entry(r) for r in log[i]]
    dump(file,log)
    dump(folder/'results.json',settle(log,schedule,now()))
    dump(feed,data)

if __name__=='__main__':main()
