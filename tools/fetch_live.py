#!/usr/bin/env python3
"""Fetch a small, fixed set of public GP element sets from CelesTrak for the live page.

Writes docs/data/sats.json. Standard library only.

Politeness rules (CelesTrak usage policy): GP data updates about every 2 hours, so this runs
every 3 hours at most, makes one request per group, runs the requests one after another with a
pause, sends a User-Agent that names the project, asks for gzip, uses CSV, and stops at the
first non-200 answer (no retries). On any error the existing file is left untouched.

Run:  python tools/fetch_live.py [--out docs/data/sats.json] [--ids asof_ids.json]
"""
import argparse, csv, gzip, io, json, os, sys, time, urllib.request
from datetime import datetime, timezone

import check_data  # same folder; python puts tools/ on the path when run as tools/fetch_live.py

BASE = "https://celestrak.org/NORAD/elements/gp.php?GROUP={g}&FORMAT=csv"
UA = "conjunction-ranker-live (student project, github.com/markgebrane/conjunction-ranker)"
PAUSE_S = 6

# (group, class label, how many to keep)
GROUPS = [
    ("stations", "station", 40),
    ("starlink", "starlink", 150),
    ("cosmos-1408-debris", "debris", 30),
    ("iridium-33-debris", "debris", 30),
    ("cosmos-2251-debris", "debris", 30),
    ("fengyun-1c-debris", "debris", 30),
]
FIELDS = ["OBJECT_NAME", "OBJECT_ID", "EPOCH", "MEAN_MOTION", "ECCENTRICITY", "INCLINATION",
          "RA_OF_ASC_NODE", "ARG_OF_PERICENTER", "MEAN_ANOMALY", "EPHEMERIS_TYPE",
          "CLASSIFICATION_TYPE", "NORAD_CAT_ID", "ELEMENT_SET_NO", "REV_AT_EPOCH", "BSTAR",
          "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT"]
NUMERIC = {"MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE", "ARG_OF_PERICENTER",
           "MEAN_ANOMALY", "BSTAR", "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT"}
INTS = {"EPHEMERIS_TYPE", "NORAD_CAT_ID", "ELEMENT_SET_NO", "REV_AT_EPOCH"}


def get(group):
    req = urllib.request.Request(BASE.format(g=group), headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        if r.status != 200:
            raise RuntimeError(f"{group}: HTTP {r.status}")
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    text = raw.decode("utf-8")
    if not text.startswith("OBJECT_NAME"):
        raise RuntimeError(f"{group}: unexpected answer: {text[:80]!r}")
    return list(csv.DictReader(io.StringIO(text)))


def clean(row, cls):
    o = {}
    for k in FIELDS:
        v = row[k]
        o[k] = float(v) if k in NUMERIC else int(float(v)) if k in INTS else v
    o["cls"] = cls
    return o


def ints_in(x, acc):
    if isinstance(x, bool):
        return
    if isinstance(x, int):
        acc.add(x)
    elif isinstance(x, dict):
        for v in list(x.keys()) + list(x.values()):
            ints_in(v, acc)
    elif isinstance(x, (list, tuple)):
        for v in x:
            ints_in(v, acc)
    elif isinstance(x, str) and x.isdigit():
        acc.add(int(x))


def pick(rows, n, priority):
    """Priority ids first, then an even spread through the rest (deterministic, sorted by id)."""
    rows = sorted(rows, key=lambda r: int(r["NORAD_CAT_ID"]))
    first = [r for r in rows if int(r["NORAD_CAT_ID"]) in priority]
    rest = [r for r in rows if int(r["NORAD_CAT_ID"]) not in priority]
    need = max(0, n - len(first))
    if need >= len(rest):
        first += rest
    elif need:
        step = len(rest) / need
        first += [rest[int(i * step)] for i in range(need)]
    return first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/data/sats.json")
    ap.add_argument("--ids", default="asof_ids.json", help="optional JSON of NORAD ids to always include")
    a = ap.parse_args()

    priority = set()
    if os.path.exists(a.ids):
        ints_in(json.load(open(a.ids)), priority)
        print(f"priority ids from {a.ids}: {len(priority)}")

    now = datetime.now(timezone.utc)
    objects, seen, dropped = [], set(), 0
    for i, (group, cls, n) in enumerate(GROUPS):
        if i:
            time.sleep(PAUSE_S)
        rows = get(group)
        # drop element sets that are too old to show (probably decayed or no longer tracked)
        fresh = [r for r in rows if check_data.epoch_age_days(r, now) <= check_data.MAX_EPOCH_AGE_D]
        dropped += len(rows) - len(fresh)
        print(f"{group}: {len(rows)} rows, {len(rows) - len(fresh)} older than {check_data.MAX_EPOCH_AGE_D:g} d")
        for r in pick(fresh, n, priority):
            nid = int(r["NORAD_CAT_ID"])
            if nid not in seen:
                seen.add(nid)
                objects.append(clean(r, cls))

    out = {
        "generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "CelesTrak GP (public)",
        "stale_dropped": dropped,
        "objects": objects,
    }
    bad = check_data.check(out, now=now)
    if bad:  # refuse to write a file the page should not show; the old file stays
        raise RuntimeError("data check failed: " + "; ".join(bad))
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    os.replace(tmp, a.out)
    print(f"wrote {a.out}: {len(objects)} objects, {os.path.getsize(a.out)} bytes")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # stop on the first error, leave the old file in place
        print("ERROR:", e, file=sys.stderr)
        sys.exit(1)
