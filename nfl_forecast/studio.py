"""Match studio. Strict week cutoffs, independent of production picks and prices."""
from collections import defaultdict
import csv
import io
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from itertools import combinations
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


# Approximate areas around open-air venues, keyed by venue, never by nominal home team.
# Only a forecast near kickoff. It must never enter the historical features.
GROUNDS = {
    "SEA00":(47.595,-122.332), "CAR00":(35.226,-80.853), "CIN00":(39.095,-84.516),
    "JAX00":(30.324,-81.638), "PIT00":(40.447,-80.016), "NAS00":(36.166,-86.771),
    "PHI00":(39.901,-75.168), "NYC01":(40.814,-74.074), "KAN00":(39.049,-94.484),
    "BUF00":(42.774,-78.79), "BAL00":(39.278,-76.623), "CHI98":(41.862,-87.617),
    "BOS00":(42.091,-71.264), "TAM00":(27.976,-82.503), "DEN00":(39.744,-105.02),
    "SFO01":(37.403,-121.97), "GNB00":(44.501,-88.062), "CLE00":(41.506,-81.7),
    "MIA00":(25.958,-80.239), "WAS00":(38.908,-76.865), "LON02":(51.604,-.067),
    "LON00":(51.556,-.28), "MEX00":(19.303,-99.151),
}


def at_kickoff(hourly,start,now):
    if not 0 < (start-now).total_seconds() <= 7*86400:
        return
    times=hourly.get("time",[])
    if not times:
        return
    i=min(range(len(times)),key=lambda i:abs(times[i]-start.timestamp()))
    if abs(times[i]-start.timestamp())>1800:
        return
    temp,wind,rain,code=(hourly[key][i] for key in ("temperature_2m","wind_speed_10m",
                                                   "precipitation_probability","weather_code"))
    if None in (temp,wind,rain,code) or not (-65<=temp<=60 and 0<=wind<400 and 0<=rain<=100):
        return
    return dict(kick=start.isoformat(),at=now.isoformat(),temp=round(temp),wind=round(wind),
                rain=int(rain),code=int(code))


def weather(rows,live):
    now=datetime.now(timezone.utc)
    games=[]
    for r in rows:
        k=r["game_id"]
        if k not in live or r["roof"]!="outdoors" or r["stadium_id"] not in GROUNDS or not r["gametime"]:
            continue
        start=datetime.fromisoformat(r["gameday"]+"T"+r["gametime"]).replace(
            tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
        if 0<(start-now).total_seconds()<7*86400:
            games.append((k,start,*GROUNDS[r["stadium_id"]]))
    if not games:
        return
    lat,lon=[",".join(str(g[i]) for g in games) for i in (2,3)]
    url=("https://api.open-meteo.com/v1/forecast?latitude="+lat+"&longitude="+lon+
         "&hourly=temperature_2m,wind_speed_10m,precipitation_probability,weather_code"+
         "&forecast_days=8&timezone=GMT&timeformat=unixtime")
    with urlopen(url,timeout=20) as res:
        sites=json.loads(res.read(2_000_000))
    if isinstance(sites,dict):
        sites=[sites]
    for g,site in zip(games,sites):
        key,kick,x,y=g
        if abs(x-site["latitude"])>.35 or abs(y-site["longitude"])>.35:
            continue
        details=at_kickoff(site["hourly"],kick,now)
        if details:
            live[key]["weather"]=details


def agreement(rows):
    names=["v1","v4","v5","v6","v7","v8","v12"]
    votes=[]
    for k,r in rows.items():
        teams=k.split("_")[2:]
        if k!=r.get("game_id") or not all(r.get(v) in teams for v in names):
            raise ValueError("Invalid ballot")
        votes.append([r[v] for v in names])
    return dict(n=len(votes), unanimous=sum(len(set(s))==1 for s in votes),
                pairs=[sum(s[i]==s[j] for s in votes) for i,j in combinations(range(7),2)])


def ballot_summary(obj):
    # Publish only aggregate pair agreement for completed weeks, without individual votes.
    previous=Path("public/studio.json")
    out=json.loads(previous.read_text()).get("agreement",{}) if previous.exists() else {}
    finished={r[0] for r in obj["past"]}
    cutoff=min((k[:7] for k in obj["live"]),default="9999_99")
    for week in sorted({k[:7] for k in finished if "2026_15"<=k[:7]<cutoff}):
        if week in out:
            continue
        url="https://raw.githubusercontent.com/marcingrien-prog/nfl-forecast-app/main/seven/ballots/"+week+".json"
        try:
            with urlopen(url,timeout=10) as res:
                batch=json.loads(res.read(100000))
            if batch and all(k in finished and k[:7]==week for k in batch):
                out[week]=agreement(batch)
        except (OSError,ValueError):
            print("No validated ballots",week)
    obj["agreement"]=out


if __name__=="__main__":
    rows=list(csv.DictReader(io.StringIO(get("schedules/games.csv").decode("utf-8-sig"))))
    obj=build(rows)
    ballot_summary(obj)
    try:
        weather(rows,obj["live"])
    except (OSError,ValueError,TypeError,KeyError,IndexError) as err:
        print("Weather unavailable",str(err)[:110])
    print("venues / vote weeks",sum("weather" in v for v in obj["live"].values()),len(obj["agreement"]))
    if len(obj["past"])<3000:
        raise ValueError("Incomplete schedule")
    print("history / profiles / replays",*[len(obj[k]) for k in ("past","live","events")],obj["validation"])
    Path("public/studio.json").write_text(json.dumps(obj,separators=(",",":"),allow_nan=False)+"\n")
