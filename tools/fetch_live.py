#!/usr/bin/env python3
"""Fetch public GP element sets from CelesTrak for the live page: the whole active catalogue
(about 17,000 satellites), the space stations, every catalogued object whose name contains
DEB (about 10,000 pieces of debris), every object whose name contains R/B (rocket bodies) and
CelesTrak's analyst group (tracked objects without an official catalogue number).

Writes docs/data/sats.json. Standard library only.

Politeness rules (CelesTrak usage policy): GP data updates about every 2 hours, so this runs
every 3 hours at most, makes one request per list (5 in all: stations, active, debris by name,
rocket bodies by name, analyst), runs the requests one after another with a pause, sends a
User-Agent that names the project, asks for gzip, uses CSV, and stops at the first non-200 answer
(no retries). On an error in one of the three core lists the existing file is left untouched. The
last two lists are optional: if one fails, no further request is made, the file is written without
the missing class and says so in "failed_groups" (the checks then skip that class for this update).

Run:  python tools/fetch_live.py [--out docs/data/sats.json] [--ids asof_ids.json]
"""
import argparse, csv, gzip, io, json, os, sys, time, urllib.request
from datetime import datetime, timezone

import check_data  # same folder; python puts tools/ on the path when run as tools/fetch_live.py

BASE = "https://celestrak.org/NORAD/elements/gp.php?{q}&FORMAT=csv"
# label -> CelesTrak query. NAME does a partial-name search (CelesTrak documents it with NAME=COSMOS 2251 DEB).
QUERY = {"stations": "GROUP=stations", "active": "GROUP=active", "debris": "NAME=DEB",
         "rocket": "NAME=R/B", "analyst": "GROUP=analyst"}
UA = "conjunction-ranker-live (student project, github.com/markgebrane/conjunction-ranker)"
PAUSE_S = 6

# (group, class label, how many to keep; None = keep all). Order matters: an object is kept in the
# first group that lists it, so stations stay "station" and are not repeated under "active".
# The class for the active group is decided per object (see classify).
GROUPS = [
    ("stations", "station", None),
    ("active", "active", None),
    ("debris", "debris", None),
    ("rocket", "rocket", None),      # optional, see OPTIONAL
    ("analyst", "analyst", None),    # optional, see OPTIONAL
]
OPTIONAL = {"rocket", "analyst"}
# Only the fields the page needs (satellite.js json2satrec reads exactly these, plus the name and
# designator for display). Dropping the rest keeps the file at about 5 MB raw, 1 MB gzipped.
FIELDS = ["OBJECT_NAME", "OBJECT_ID", "EPOCH", "MEAN_MOTION", "ECCENTRICITY", "INCLINATION",
          "RA_OF_ASC_NODE", "ARG_OF_PERICENTER", "MEAN_ANOMALY", "NORAD_CAT_ID", "BSTAR",
          "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT"]
NUMERIC = {"MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE", "ARG_OF_PERICENTER",
           "MEAN_ANOMALY", "BSTAR", "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT"}
INTS = {"NORAD_CAT_ID"}


def classify(row, default):
    """Starlink by name inside the active list; everything else active stays 'active'."""
    if default == "active" and row["OBJECT_NAME"].upper().startswith("STARLINK"):
        return "starlink"
    return default


def is_debris(row):
    """A NAME=DEB search matches any name containing DEB; keep only real debris names (' DEB')."""
    return " DEB" in row["OBJECT_NAME"].upper()


def is_rocket(row):
    """A NAME=R/B search matches any name containing R/B; keep rocket bodies, not their debris (' DEB')."""
    n = row["OBJECT_NAME"].upper()
    return "R/B" in n and " DEB" not in n


def get(group):
    req = urllib.request.Request(BASE.format(q=QUERY[group]), headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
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
    objects, seen, dropped, group_rows, failed = [], set(), 0, {}, []
    for i, (group, cls, n) in enumerate(GROUPS):
        if failed:
            # an optional list failed: make no further request this time, and say that the lists
            # not requested are missing too (so the checks skip them instead of refusing the file)
            failed.extend(g for g, _, _ in GROUPS[i:] if g in OPTIONAL and g not in failed)
            break
        if i:
            time.sleep(PAUSE_S)
        try:
            rows = get(group)
        except Exception as e:
            if group not in OPTIONAL:
                raise
            print(f"WARNING: optional list {group} failed ({e}); continuing without it", file=sys.stderr)
            failed.append(group)
            continue
        if group == "debris":
            rows = [r for r in rows if is_debris(r)]
        elif group == "rocket":
            rows = [r for r in rows if is_rocket(r)]
        group_rows[group] = len(rows)
        # drop element sets that are too old to show (probably decayed or no longer tracked)
        fresh = [r for r in rows if check_data.epoch_age_days(r, now) <= check_data.MAX_EPOCH_AGE_D]
        dropped += len(rows) - len(fresh)
        print(f"{group}: {len(rows)} rows, {len(rows) - len(fresh)} older than {check_data.MAX_EPOCH_AGE_D:g} d")
        chosen = fresh if n is None else pick(fresh, n, priority)
        for r in chosen:
            nid = int(r["NORAD_CAT_ID"])
            if nid not in seen:
                seen.add(nid)
                objects.append(clean(r, classify(r, cls)))

    counts = {}
    for o in objects:
        counts[o["cls"]] = counts.get(o["cls"], 0) + 1
    out = {
        "generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "CelesTrak GP (public)",
        "counts": counts,                 # objects in this file, by class
        "group_rows": group_rows,         # rows CelesTrak returned per group (the catalogue size)
        "stale_dropped": dropped,
        "failed_groups": failed,          # optional lists that could not be fetched this time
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
