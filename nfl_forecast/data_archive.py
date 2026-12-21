"""Download and audit a pinned snapshot of nflverse release assets."""
import argparse
import hashlib
import os
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "data" / "archive"
API = "https://api.github.com/repos/nflverse/nflverse-data/releases?per_page=100"
TAGS = ("pbp", "weekly_rosters", "injuries", "snap_counts", "depth_charts", "pbp_participation", "nextgen_stats", "ftn_charting", "stats_team")
HEADERS = {"User-Agent": "nfl-forecast-lab/0.1", "Accept": "application/vnd.github+json"}


def get_json(url):
    with urlopen(Request(url, headers=HEADERS), timeout=60) as response:
        return json.load(response)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def select_assets(releases, through_season, tags=TAGS):
    out = []
    for release in releases:
        tag = release["tag_name"]
        if tag not in tags:
            continue
        for asset in release["assets"]:
            name = asset["name"]
            if not name.endswith(".parquet"):
                continue
            years = [int(y) for y in re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", name)]
            if years and max(years) > through_season:
                continue
            # stats_team has multiple granularity variants; weekly is sufficient.
            if tag == "stats_team" and "_week_" not in name:
                continue
            out.append({"tag": tag, "name": name, "url": asset["browser_download_url"], "size": asset["size"], "asset_id": asset["id"], "updated_at": asset["updated_at"], "release_id": release["id"], "license": "CC BY-SA 4.0" if tag == "ftn_charting" else "CC BY 4.0"})
    return sorted(out, key=lambda a: (a["tag"], a["name"]))


def download(asset, previous=None):
    folder = DEST / asset["tag"]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / asset["name"]
    if (target.exists() and previous and target.stat().st_size == asset["size"]
            and previous.get("asset_id") == asset["asset_id"]
            and previous.get("updated_at") == asset["updated_at"]
            and sha256(target) == previous.get("sha256")):
        return {**asset, "file": str(target.relative_to(ROOT)), "sha256": sha256(target), "status": "verified_existing"}
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(3):
        try:
            with urlopen(Request(asset["url"], headers=HEADERS), timeout=120) as response, partial.open("wb") as handle:
                while chunk := response.read(1024 * 1024):
                    handle.write(chunk)
            if partial.stat().st_size != asset["size"]:
                raise ValueError(f"size mismatch: {partial.stat().st_size} != {asset['size']}")
            partial.replace(target)
            return {**asset, "file": str(target.relative_to(ROOT)), "sha256": sha256(target), "status": "downloaded"}
        except Exception as exc:
            if attempt == 2:
                return {**asset, "status": "failed", "error": str(exc)}
            time.sleep(2 ** attempt)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--through-season", type=int, default=2026)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--catalog-only", action="store_true")
    parser.add_argument("--tags", nargs="+", choices=TAGS, default=list(TAGS))
    args = parser.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    metadata = os.environ.get("NFL_PBP_METADATA")
    if metadata and args.tags == ["pbp"]:
        release = json.loads(Path(metadata).read_text(encoding="utf-8"))
        if release.get("tag_name") != "pbp" or not release.get("assets"):
            raise ValueError("Invalid nflverse pbp release")
        releases = [release]
    else:
        releases = get_json(API)
    assets = select_assets(releases, args.through_season, set(args.tags))
    if not assets:
        raise ValueError("No matching assets in release")
    catalog = {"source_api": API, "captured_utc": datetime.now(timezone.utc).isoformat(), "through_season": args.through_season, "assets": assets}
    (DEST / "catalog.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    print(f"Catalog: {len(assets)} assets, {sum(a['size'] for a in assets) / 1e6:.1f} MB", flush=True)
    if args.catalog_only:
        return
    results = []
    old_manifest = DEST / "manifest.json"
    previous = {}
    if old_manifest.exists():
        previous = {(a["tag"], a["name"]): a for a in json.loads(old_manifest.read_text(encoding="utf-8"))["assets"]}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(download, a, previous.get((a["tag"], a["name"]))): a for a in assets}
        for future in as_completed(futures):
            item = future.result()
            results.append(item)
            print(f"{len(results)}/{len(assets)} {item['status']} {item['tag']}/{item['name']}", flush=True)
    report = {"captured_utc": datetime.now(timezone.utc).isoformat(), "source_api": API, "through_season": args.through_season, "count": len(results), "failed": sum(r["status"] == "failed" for r in results), "total_bytes": sum(r["size"] for r in results if r["status"] != "failed"), "assets": sorted(results, key=lambda a: (a["tag"], a["name"]))}
    (DEST / "manifest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Finished: {report['count'] - report['failed']}/{report['count']} files", flush=True)
    if report["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
