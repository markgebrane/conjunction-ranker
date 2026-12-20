"""Download SpaceX's published Starlink ephemerides for a chosen set of satellites, thinned, for validation.

SpaceX mirrors the files it uploads to space-track.org on starlink.com (public, no login). One file per satellite, about 2 MB
each, 72 h at a 60 s step, updated every 8 h, with the position and velocity covariance. Only the satellites you list are fetched
and only every --stride-th time step is kept (default 10 min), with the covariance diagonal: about 45 KB per satellite.

    python fetch_ephem.py asof_ids.json --out data/ephem                 # the 100 validation assets
    python fetch_ephem.py asof_ids.json --out data/ephem --dry-run       # list what would be fetched

Be polite: sequential requests, a pause between files, a User-Agent that says who you are, stop on the first error. No terms of
use were found for the mirror, so the output goes under data/ephem/, which must stay OUT of git (like data/history/). Only fitted
numbers and plots derived from it belong in the repo. Run it three times a day (every 8 h) to accumulate releases.
"""
import argparse
import datetime as dt
import json
import pathlib
import sys
import time

import numpy as np
import requests

import mitc

BASE = "https://api.starlink.com/public-files/ephemerides/"


def parse_manifest(text):
    """[(norad, filename)] for every MEME_<norad>_... line of MANIFEST.txt."""
    out = []
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("MEME_") and ln.endswith(".txt"):
            parts = ln.split("_")
            if len(parts) > 2 and parts[1].isdigit():
                out.append((int(parts[1]), ln))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids_json", help='JSON with "assets": [NORAD ids] (asof_ids.json works)')
    ap.add_argument("--out", default="data/ephem")
    ap.add_argument("--stride", type=int, default=10, help="keep every n-th time step (60 s steps: 10 = 10 min)")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between files")
    ap.add_argument("--limit", type=int, default=0, help="fetch only the first N satellites (sorted by NORAD id); 0 = all")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ids = {int(i) for i in json.loads(pathlib.Path(args.ids_json).read_text())["assets"]}
    s = requests.Session()
    s.headers["User-Agent"] = "conjunction-ranker (student project; contact via github.com/markgebrane)"
    r = s.get(BASE + "MANIFEST.txt", timeout=120)
    if r.status_code != 200:
        sys.exit(f"MANIFEST.txt: HTTP {r.status_code}; stopping.")
    wanted = [(n, f) for n, f in parse_manifest(r.text) if n in ids]
    missing = sorted(ids - {n for n, _ in wanted})
    print(f"{len(wanted)} of {len(ids)} satellites are in the manifest" + (f"; not listed: {missing}" if missing else ""))
    wanted.sort()
    if args.limit:
        wanted = wanted[:args.limit]
        print(f"--limit {args.limit}: fetching the first {len(wanted)} by NORAD id")
    if args.dry_run:
        return
    out = pathlib.Path(args.out) / dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for k, (norad, fname) in enumerate(wanted, 1):
        r = s.get(BASE + fname, timeout=180)
        if r.status_code != 200:
            sys.exit(f"{fname}: HTTP {r.status_code}; stopping after {k - 1} files.")
        e = mitc.parse(r.text, stride=args.stride)
        np.savez_compressed(out / f"{norad}.npz", t_ms=e["t_ms"], r=e["r"], v=e["v"], cov_diag=e["cov_diag"],
                            created_ms=e["created_ms"], start_ms=e["start_ms"], stop_ms=e["stop_ms"],
                            source=e["source"], cov_frame=e["cov_frame"], filename=fname)
        total += len(r.content)
        if k % 10 == 0 or k == len(wanted):
            print(f"[{k}/{len(wanted)}] {total / 1e6:.0f} MB downloaded", flush=True)
        time.sleep(args.pause)
    print(f"saved {len(wanted)} satellites -> {out}")


if __name__ == "__main__":
    main()
