"""Download historical element sets from Space-Track for a sample of objects, to fit position error vs element age.

Credentials come from the environment only (never a file, never the command line):
    SPACETRACK_USER, SPACETRACK_PASS

    python fetch_history.py data/raw/2026-12-20 --per-class 150 --days 30

Output goes to data/history/<date>/ as gzipped JSON. That folder is in .gitignore ON PURPOSE:
Space-Track's terms restrict redistributing the data, so it must never be committed. Only fitted
parameters and plots derived from it belong in the repo. Check the current terms and query limits at
space-track.org before large pulls. This script paces itself well under the published limits, skips
chunks it already has (so a rerun costs nothing), and stops on the first error instead of retrying.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import pathlib
import random
import sys
import time

import requests

import screen

BASE = "https://www.space-track.org"
PAUSE_S = 13          # about 4-5 queries a minute, i.e. under 300 an hour
CHUNK = 25            # NORAD ids per query


def pick_sample(folder, per_class, seed=1):
    """Random sample of NORAD ids: maneuvering assets (Starlink) and non-maneuvering debris, separately."""
    recs = screen.load(folder)
    ids = {"asset": [], "debris": []}
    for group, fields, _ in recs:
        ids["asset" if group in screen.ASSET_GROUPS else "debris"].append(int(fields["NORAD_CAT_ID"]))
    rng = random.Random(seed)
    return {k: sorted(rng.sample(v, min(per_class, len(v)))) for k, v in ids.items()}


def login(session):
    user, pw = os.environ.get("SPACETRACK_USER"), os.environ.get("SPACETRACK_PASS")
    if not user or not pw:
        sys.exit("Set SPACETRACK_USER and SPACETRACK_PASS in the environment (Codespaces secrets).")
    r = session.post(f"{BASE}/ajaxauth/login", data={"identity": user, "password": pw}, timeout=60)
    if r.status_code != 200 or "Failed" in r.text[:200]:
        sys.exit(f"Space-Track login failed (HTTP {r.status_code}). Check the credentials; not retrying.")


def query_url(ids, days):
    idlist = ",".join(str(i) for i in ids)
    return (f"{BASE}/basicspacedata/query/class/gp_history/NORAD_CAT_ID/{idlist}"
            f"/EPOCH/%3Enow-{days}/orderby/NORAD_CAT_ID%20asc,EPOCH%20asc/format/json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="snapshot folder used to choose the sample")
    ap.add_argument("--per-class", type=int, default=150, help="objects per class (assets, debris)")
    ap.add_argument("--days", type=int, default=30, help="how far back to fetch")
    ap.add_argument("--out", default=None)
    ap.add_argument("--dry-run", action="store_true", help="show the plan, make no requests")
    args = ap.parse_args()

    sample = pick_sample(args.folder, args.per_class)
    out = pathlib.Path(args.out or f"data/history/{dt.datetime.utcnow():%Y-%m-%d}")
    plan = [(cls, ids[i:i + CHUNK]) for cls, ids in sample.items() for i in range(0, len(ids), CHUNK)]
    n_q = len(plan)
    print(f"{sum(len(v) for v in sample.values())} objects, {n_q} queries, about {n_q * PAUSE_S / 60:.1f} min -> {out}")
    if args.dry_run:
        return
    out.mkdir(parents=True, exist_ok=True)

    s = requests.Session()
    s.headers["User-Agent"] = "conjunction-ranker (student project; contact via github.com/markgebrane)"
    login(s)
    rows_total = 0
    try:
        for n, (cls, ids) in enumerate(plan, 1):
            path = out / f"{cls}_{ids[0]}_{ids[-1]}.json.gz"
            if path.exists():
                print(f"[{n}/{n_q}] have {path.name}")
                continue
            r = s.get(query_url(ids, args.days), timeout=180)
            if r.status_code != 200:
                sys.exit(f"HTTP {r.status_code} on query {n}; stopping. Wait before rerunning (rate limit?). Body: {r.text[:200]!r}")
            data = r.json()
            if not isinstance(data, list):
                sys.exit(f"Unexpected response on query {n}: {str(data)[:200]!r}")
            with gzip.open(path, "wt") as f:
                json.dump(data, f)
            rows_total += len(data)
            print(f"[{n}/{n_q}] {cls}: {len(data)} element sets for {len(ids)} objects", flush=True)
            time.sleep(PAUSE_S)
    finally:
        try:
            s.get(f"{BASE}/ajaxauth/logout", timeout=30)
        except requests.RequestException:
            pass
    print(f"done: {rows_total} new element sets in {out}")


if __name__ == "__main__":
    main()
