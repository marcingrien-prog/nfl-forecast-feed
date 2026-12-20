"""Public NFL roster facts for upcoming regular-season games. No probability edits."""
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
import json
from .pregame import asset, dt, chart

ROOT = Path(__file__).resolve().parents[1]
LINE = set('OT OG OL C T G LG RG LT RT'.split())

def build(feed, snaps, injuries, charts, notices, at):
    year,week = int(feed['season']),int(feed['week'])
    records = {}
    teams = {}
    for r in snaps:
        if r['game_type']!='REG' or r['season']!=year or r['week']>=week or not r['gsis_id']:
            continue
        teams.setdefault(r['team'],{}).setdefault(r['week'],{})[r['gsis_id']]=r
    for g in feed['games']:
        if g.get('game_type','REG')!='REG' or not g.get('kickoff_utc'):continue
        kick=dt(g['kickoff_utc'])
        if at>=kick:continue
        i=g['game_id']
        if i!=f"{year}_{week:02}_{g['away_team']}_{g['home_team']}":raise ValueError(i)
        entry=dict(game_id=i,kickoff_utc=g['kickoff_utc'],checked=at.isoformat(),teams={})
        for team in [g['away_team'],g['home_team']]:
            past=teams.get(team,{})
            weeks=sorted(past)[-4:]
            side={'line':[],'defense':[],'qb':[],'coverage':False}
            reports=[r for r in injuries if r['season']==year and r['week']==week and r['team']==team and r['game_type']=='REG']
            excluded={r['gsis_id'] for r in reports if r['report_status']=='Out' and r['gsis_id']}
            if weeks and weeks[-1]>=week-2:
                recent=past[weeks[-1]]
                top=sorted([(r['offense_snaps'] or 0,k) for k,r in recent.items() if r['position']=='QB'],reverse=True)
                if top and top[0][0]>0 and (len(top)==1 or top[0][0]>top[1][0]):
                    key=top[0][1]
                    previous=recent[key]['player']
                    current=charts.get(team,{}).get('slots',{}).get('QB')
                    if key in excluded:side['qb'].append(previous+' (poprzedni QB) poza grą')
                    if current and current['id']!=key:
                        if current['id'] in excluded:side['qb'].append(current['name']+' (QB z listy) poza grą')
                        else:side['depth']=[previous,current['name']]
                if len(weeks)==4 and reports:
                    side['coverage']=True
                    for pid in sorted(excluded):
                        data=[past[n].get(pid,{}) for n in weeks]
                        for group,field in [('defense','defense_pct'),('line','offense_pct')]:
                            if median(r.get(field) or 0 for r in data)<.60:continue
                            row=next(r for r in reversed(data) if r)
                            if group=='defense' or row['position'] in LINE:
                                side[group].append(row['player'])
            note=notices.get(i,{}).get(team)
            if note and dt(note['published'])<=at<kick and note['kickoff_utc']==g['kickoff_utc']:
                side['notice']=note
            entry['teams'][team]=side
        records[i]=entry
    return records

def main():
    import polars as pl
    import io
    path=ROOT/'public'
    feed=json.loads((path/'forecast.json').read_text())
    year=int(feed['season'])
    if not any(g.get('game_type','REG')=='REG' and g.get('kickoff_utc') and dt(g['kickoff_utc'])>datetime.now(timezone.utc) for g in feed['games']):return
    def rows(name,cols):
        return pl.read_parquet(io.BytesIO(asset(f'{name}_{year}.parquet')),columns=cols.split()).to_dicts()
    snaps=rows('snap_counts/snap_counts_new','team gsis_id game_type season week offense_snaps position player offense_pct defense_pct')
    injuries=rows('injuries/injuries','season game_type team gsis_id week report_status')
    raw=asset(f'depth_charts/depth_charts_{year}.parquet')
    at=datetime.now(timezone.utc)
    notices=json.loads((ROOT/'club_notices.json').read_text(encoding='utf-8-sig'))
    data=build(feed,snaps,injuries,chart(raw,at),notices,at)
    if data:
        (path/'availability.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf8')
if __name__=='__main__':main()
