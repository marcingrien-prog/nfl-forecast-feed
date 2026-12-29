"""Match studio. Strict week cutoffs, independent of production picks and prices."""
from collections import defaultdict
import csv
import io
import json
import math
from pathlib import Path
from statistics import mean
from urllib.request import urlopen

SOURCE = "https://github.com/nflverse/nflverse-data/releases/download/"


def get(path):
    with urlopen(SOURCE + path, timeout=60) as f:
        return f.read(70_000_000)


def season_data(rows):
    # Last five *completed* regular season games. Regress Elo at season boundary.
    elo = defaultdict(lambda: 1500.)
    form = defaultdict(list)
    totals = defaultdict(list)
    archive, profiles, buckets = [], {}, [[0, 0], [0, 0]]
    weeks = defaultdict(list)
    for r in rows:
        if r["game_type"] == "REG":
            weeks[int(r["season"]), int(r["week"])].append(r)
    for (year, week), games in sorted(weeks.items()):
        if week == 1:
            for team in elo:
                elo[team] = 1500 + (elo[team]-1500)*.67
        pending = []
        for g in games:
            h, a = [dict(OAK="LV", SD="LAC", STL="LA").get(g[k], g[k])
                    for k in ("home_team", "away_team")]
            bias = 0 if g["location"] == "Neutral" else 48
            p = 1/(1+10**((elo[a]-elo[h]-bias)/400))
            diff = sum(form[h][-5:])-sum(form[a][-5:])
            total = mean(totals[h][-5:]+totals[a][-5:] or [44])
            rest = int(g["home_rest"] or 7)-int(g["away_rest"] or 7)
            gid = g["game_id"]
            if year >= 2011:
                profiles[gid] = dict(elo=round(p,4), form=round(diff,2), total=round(total,1),
                                     rest=rest, roof=g["roof"], stadium=g["stadium"])
            if not (g["home_score"] and g["away_score"]):
                continue
            hs, aws = int(g["home_score"]), int(g["away_score"])
            y = 1 if hs > aws else 0 if hs < aws else .5
            pending += [(h, y-p, hs+aws), (a, p-y, hs+aws)]
            if 2019 <= year <= 2025 and max(p, 1-p) >= .65 and y != .5:
                sign = 1 if p > .5 else -1
                flagged = diff*sign <= -1 or rest*sign <= -3 or week == (17 if year < 2021 else 18)
                grp = buckets[int(flagged)]
                grp[0] += int((p-.5)*(y-.5) < 0)
                grp[1] += 1
            if year >= 2011:
                archive.append([gid,aws,hs,int(g["overtime"] or 0),round(p*10000),round(total*10),
                                round(diff*100),rest])
        for team, error, n in pending:
            elo[team] += 23*error
            form[team].append(error)
            totals[team].append(n)
    return archive, profiles, buckets


def play_data(raw, finished):
    import polars as pl
    fields = ("game_id play_id posteam defteam qtr time total_away_score total_home_score "
              "interception fumble_lost sack qb_hit qb_dropback rush_attempt yards_gained "
              "qb_kneel play_type").split()
    data = pl.read_parquet(io.BytesIO(raw),columns=fields).sort(["game_id","play_id"])
    events, stats = defaultdict(list), defaultdict(lambda:defaultdict(lambda:[0]*7))
    last = {}
    for gid, _, off, opp, quarter, clock, away, home, pick, lost, sack, hit, drop, run, yards, kneel, kind in data.iter_rows():
        if gid not in finished or not quarter or kind == "no_play":
            continue
        if away is not None and home is not None:
            current = (int(away),int(home))
            old = last.get(gid,(0,0))
            if current != old or pick or lost:
                scorer = gid.split("_")[2 if current[0]>old[0] else 3]
                events[gid].append([int(quarter),clock or "00:00",*current,
                                    "INT" if pick else "FUM" if lost else "PTS",
                                    (off or "") if pick or lost else scorer])
            last[gid] = current
        if not off or not opp or kneel or kind not in ("pass","run"):
            continue
        s = stats[gid][off]
        if drop:
            s[0]+=1
            s[1]+=int(bool(hit))
            s[2]+=int(bool(sack))
        elif run and yards is not None:
            s[3]+=1
            s[4]+=int(yards)
        s[5]+=int(bool(pick or lost))
        stats[gid][opp][6]+=int(bool(pick or lost))
    return {k:v for k,v in events.items() if last.get(k)==finished[k]}, stats


def build(rows, with_plays=True):
    past, profiles, test=season_data(rows)
    year=max(int(r["season"]) for r in rows if r["home_score"])
    finished={k:(a,h) for k,a,h,*_ in past if k.startswith(str(year)+"_")}
    events, stats={},{}
    if with_plays:
        events,stats=play_data(get(f"pbp/play_by_play_{year}.parquet"),finished)
        if len(finished)>=20 and len(events)<len(finished)*.75:
            raise ValueError("Incomplete play-by-play. Keep previous snapshot.")
    live={}
    for gid, profile in profiles.items():
        if gid in finished or gid[:4]<str(year):
            continue
        for t in gid.split("_")[2:]:
            prev=[k for k in finished if k[:4]==gid[:4] and k[:7]<gid[:7] and t in k.split("_")[2:]][-5:]
            if not prev or any(k not in stats or t not in stats[k] for k in prev):
                continue
            s=[stats[k][t] for k in prev]
            allowed=[stats[k][next(team for team in k.split("_")[2:] if team!=t)] for k in prev]
            profile[t]=dict(n=len(prev),attack=list(map(sum,zip(*s))),against=list(map(sum,zip(*allowed))),
                            multi=sum(x[6]>=2 for x in s))
        live[gid]=profile
    replay={k:events[k] for k in list(finished)[-48:] if k in events}
    return dict(schema=1, past=past, live=live, validation=test, events=replay)


if __name__=="__main__":
    obj=build(list(csv.DictReader(io.StringIO(get("schedules/games.csv").decode("utf-8-sig")))))
    if len(obj["past"])<3000:
        raise ValueError("Incomplete schedule")
    print("history / profiles / replays",*[len(obj[k]) for k in ("past","live","events")],obj["validation"])
    Path("public/studio.json").write_text(json.dumps(obj,separators=(",",":"),allow_nan=False)+"\n")
