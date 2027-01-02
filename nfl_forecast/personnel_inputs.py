"""Public nflverse data for the isolated roster study. No production writes."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
LINE = {"C","G","T","OG","OT","OL","LG","RG","LT","RT","OC","G/C","G/T","T/G"}
ALIAS = {"OAK":"LV", "SD":"LAC", "STL":"LA", "LAR":"LA", "WSH":"WAS",
         "JAC":"JAX","ARI":"ARI","ARZ":"ARI","BAL":"BAL","BLT":"BAL","CLV":"CLE",
         "HST":"HOU","SL":"LA","KAN":"KC","SFO":"SF","TAM":"TB","NOR":"NO",
         "NWE":"NE","GNB":"GB","LVR":"LV","SDG":"LAC"}


def club(code):
    return ALIAS.get(code, code)


def download_inputs(folder):
    from .data_archive import download, select_assets
    tags = ("nextgen_stats", "snap_counts")
    releases = [json.loads((folder / (tag+".json")).read_text()) for tag in tags]
    assets = []
    for a in select_assets(releases, 2026, tags):
        name = a["name"]
        years = [int(y) for y in re.findall(r"(?<!\d)20\d\d(?!\d)",name)]
        if years and max(years)<2016:
            continue
        # Match nflreadr::load_snap_counts exactly. The release also contains a
        # parallel snap_counts_new_ series: never merge two revisions of the same play counts.
        if a["tag"] == "snap_counts" and not re.fullmatch(r"snap_counts_20[0-9]{2}\.parquet",name):
            continue
        if a["tag"] == "nextgen_stats" and name != "ngs_passing.parquet":
            continue
        if not re.fullmatch(r"[a-zA-Z0-9._-]+",name):
            raise ValueError(name)
        assets.append(a)
    for tag in tags:
        if not any(a["tag"]==tag for a in assets):
            raise ValueError(str([s["name"] for r in releases if r["tag_name"]==tag for s in r["assets"]])[:1500])
    if {a["name"] for a in assets if a["tag"]=="snap_counts"} != {f"snap_counts_{y}.parquet" for y in range(2016,2027)}:
        raise ValueError("Incomplete annual PFR series")
    print("Selected inputs", [a["name"] for a in assets], flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        out = list(pool.map(download, assets))
    (ROOT/"data/archive/personnel-manifest.json").write_text(json.dumps(out,indent=2))
    if any(a["status"]=="failed" for a in out):
        raise ValueError(str([a for a in out if a["status"]=="failed"])[:1200])


def ngs_index(rows):
    ngs = {}
    for r in rows:
        year, week = int(r["season"]), int(r["week"])
        if r["season_type"]!="REG" or week<1 or not 2016<=year<=2026:
            continue
        pid = r["player_gsis_id"]
        vals = [r["attempts"],r["completion_percentage_above_expectation"],r["avg_time_to_throw"]]
        if not pid or None in vals:
            continue
        n, cpoe, sec = map(float,vals)
        if not (0<n<100 and -100<=cpoe<=100 and 0<sec<10):
            continue
        key = (year,week,pid)
        if key in ngs and ngs[key]!=(n,cpoe,sec):
            raise ValueError(f"Conflicting NGS player/week {key}")
        ngs[key]=(n,cpoe,sec)
    return ngs


def line_index(rows):
    groups=defaultdict(dict)
    for r in rows:
        if r["position"] not in LINE or not r["pfr_player_id"] or not r["offense_snaps"]:
            continue
        key = (r["game_id"],club(r["team"]))
        pid=r["pfr_player_id"]
        groups[key][pid]=max(groups[key].get(pid,0),int(r["offense_snaps"]))
    # At least five listed linemen required. Do not infer continuity from partial rows.
    return {key:tuple(sorted(values,key=lambda x:(-values[x],x))[:5])
            for key,values in groups.items() if len(values)>=5}


def inputs():
    import polars as pl
    manifest=json.loads((ROOT/"data/archive/personnel-manifest.json").read_text())
    def rows(tag,cols):
        for a in manifest:
            if a["tag"]!=tag: continue
            frame=pl.read_parquet(ROOT/a["file"])
            if not set(cols)<=set(frame.columns):
                raise ValueError(f"{a['name']}: {frame.columns}")
            yield from frame.select(cols).iter_rows(named=True)
    ngs=ngs_index(rows("nextgen_stats",["season","week","season_type","player_gsis_id",
                                       "attempts","completion_percentage_above_expectation","avg_time_to_throw"]))
    lines=line_index(rows("snap_counts",["game_id","pfr_player_id","position","team","offense_snaps"]))
    print("NGS season coverage",sorted(Counter(k[0] for k in ngs).items()))
    print("Offensive line coverage",sorted(Counter(str(k[0])[:4] for k in lines).items()))
    if len(ngs)<3500 or len(lines)<3500:
        raise ValueError("Insufficient roster coverage")
    return ngs,lines


if __name__=="__main__":
    download_inputs(Path(sys.argv[1]))
    inputs()
