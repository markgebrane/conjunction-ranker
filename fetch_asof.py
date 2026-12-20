"""Rebuild the element sets an external screener (SOCRATES) was using at a past moment, from Space-Track history.

For each object, take the newest element set with epoch <= the target time and save a snapshot folder that
screen.py can read (assets in starlink.json.gz, everything else in debris.json.gz). Run screen.py on it with
--start set to the screener's window start, and the two runs share the same element epochs: a fair comparison.

    python fetch_asof.py asof_ids.json --asof "2026-12-18 22:15:56" --out data/history/asof_socrates

Credentials: SPACETRACK_USER / SPACETRACK_PASS from the environment only (the output folder is under
data/history/, which is gitignored on purpose: Space-Track data must not be committed).
"""
import argparse
import datetime as dt
import gzip
import json
import pathlib
import sys
import time

import requests

import fetch_history as fh
from fit_error import normalize

LOOKBACK_D = 21   # debris element sets can be many days old; SOCRATES used whatever it had


def query_url(ids, t0, t1):
    idlist = ",".join(str(i) for i in ids)
    return (f"{fh.BASE}/basicspacedata/query/class/gp_history/NORAD_CAT_ID/{idlist}"
            f"/EPOCH/{t0:%Y-%m-%d}%20{t0:%H:%M:%S}--{t1:%Y-%m-%d}%20{t1:%H:%M:%S}"
            f"/orderby/NORAD_CAT_ID%20asc,EPOCH%20asc/format/json")


def newest_before(rows, t1):
    """{norad: record} keeping, per object, the latest element set with epoch <= t1."""
    best = {}
    for rec in rows:
        f = normalize(rec)
        e = dt.datetime.fromisoformat(f["EPOCH"])
        if e > t1:
            continue
        k = str(f["NORAD_CAT_ID"])
        if k not in best or e > dt.datetime.fromisoformat(best[k]["EPOCH"]):
            best[k] = f
    return best


def implied_epochs(csv_path):
    """{norad: element epoch SOCRATES used}, from its "days since epoch" at each event's TCA.

    SOCRATES says its data is "as of" one time, but its element sets can be hours older. The epoch
    implied by each event (TCA minus days since epoch) is consistent per object (within about a
    minute), so it identifies the exact set it used.
    """
    import pandas as pd
    d = pd.read_csv(csv_path)
    tca = pd.to_datetime(d["tca_utc"])
    out = {}
    for who, days in (("asset_norad", "gp_days_asset"), ("debris_norad", "gp_days_debris")):
        secs = ((tca - pd.to_timedelta(d[days], unit="D")) - pd.Timestamp("1970-01-01")).dt.total_seconds()
        for k, v in secs.groupby(d[who].astype(int)).median().items():
            out[str(int(k))] = dt.datetime(1970, 1, 1) + dt.timedelta(seconds=float(v))
    return out


def nearest_to(rows, targets, t1, tol_min=20.0):
    """{norad: record}: the set whose epoch is closest to the object's target epoch (within tol_min);
    objects without a target, or without a set that close, fall back to the newest set <= t1.
    Also returns the ids that fell back although a target existed."""
    best = newest_before(rows, t1)
    fell_back = []
    by_obj = {}
    for rec in rows:
        f = normalize(rec)
        by_obj.setdefault(str(f["NORAD_CAT_ID"]), []).append(f)
    for k, tgt in targets.items():
        cands = by_obj.get(k)
        if not cands:
            continue
        f = min(cands, key=lambda r: abs((dt.datetime.fromisoformat(r["EPOCH"]) - tgt).total_seconds()))
        if abs((dt.datetime.fromisoformat(f["EPOCH"]) - tgt).total_seconds()) <= tol_min * 60:
            best[k] = f
        else:
            fell_back.append(k)
    return best, fell_back


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids_json", help='{"assets": [...], "debris": [...]} NORAD ids')
    ap.add_argument("--asof", required=True, help='UTC, e.g. "2026-12-18 22:15:56"')
    ap.add_argument("--out", required=True)
    ap.add_argument("--lookback", type=float, default=LOOKBACK_D, help="days before --asof to search for the newest element set")
    ap.add_argument("--match", default=None, help="socrates_asof.csv: pick each object's set nearest the epoch SOCRATES used, not the newest")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    t1 = dt.datetime.fromisoformat(args.asof.replace(" ", "T"))
    t0 = t1 - dt.timedelta(days=args.lookback)
    ids = json.loads(pathlib.Path(args.ids_json).read_text())
    targets = implied_epochs(args.match) if args.match else {}
    if targets:
        print(f"matching the epochs SOCRATES used for {len(targets)} objects")
    plan = [(cls, v[i:i + fh.CHUNK]) for cls, v in ids.items() for i in range(0, len(v), fh.CHUNK)]
    print(f"{sum(len(v) for v in ids.values())} objects, {len(plan)} queries, about {len(plan) * fh.PAUSE_S / 60:.1f} min -> {args.out}")
    if args.dry_run:
        return
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "conjunction-ranker (student project; contact via github.com/markgebrane)"
    fh.login(s)
    kept = {"assets": [], "debris": []}
    try:
        for n, (cls, chunk) in enumerate(plan, 1):
            r = s.get(query_url(chunk, t0, t1), timeout=180)
            if r.status_code != 200:
                sys.exit(f"HTTP {r.status_code} on query {n}; stopping. Body: {r.text[:200]!r}")
            data = r.json()
            if not isinstance(data, list):
                sys.exit(f"Unexpected response on query {n}: {str(data)[:200]!r}")
            best, fell_back = nearest_to(data, targets, t1)
            if fell_back:
                print(f"    no set within 20 min of the SOCRATES epoch for {fell_back}; used the newest set instead")
            missing = [i for i in chunk if str(i) not in best]
            kept[cls].extend(best.values())
            print(f"[{n}/{len(plan)}] {cls}: {len(best)} of {len(chunk)} objects" + (f", missing {missing}" if missing else ""), flush=True)
            time.sleep(fh.PAUSE_S)
    finally:
        try:
            s.get(f"{fh.BASE}/ajaxauth/logout", timeout=30)
        except requests.RequestException:
            pass
    for cls, name in (("assets", "starlink"), ("debris", "debris")):
        with gzip.open(out / f"{name}.json.gz", "wt") as f:
            json.dump(kept[cls], f, separators=(",", ":"))
    ages = [(t1 - dt.datetime.fromisoformat(r["EPOCH"])).total_seconds() / 3600 for v in kept.values() for r in v]
    print(f"saved {len(kept['assets'])} assets, {len(kept['debris'])} debris; element age at {t1:%Y-%m-%d %H:%M}: median {sorted(ages)[len(ages)//2]:.1f} h, max {max(ages):.1f} h")


if __name__ == "__main__":
    main()
