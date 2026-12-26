#!/usr/bin/env python3
"""Append one row per UTC day to docs/data/growth.csv. Standard library only.

Usage:  python tools/append_growth.py LIVE_SATS_JSON docs/data/growth.csv

LIVE_SATS_JSON is a copy of the sats.json that is live on the site (the daily-snapshot workflow
downloads it). The row records how many objects the public CelesTrak catalogue held that day,
so the page can show growth. Rules:
  - the file must pass tools/check_data.py, and be at most 12 hours old, or nothing is written;
  - one row per day: if the day (UTC date of generated_utc) is already there, nothing is written;
  - the file is created with a header if it does not exist.
Exit code 0 = row written or day already present, 1 = refused (reason printed).
"""
import csv, json, os, sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_data

HEADER = ["date", "generated_utc", "catalogue_rows", "objects", "starlink", "active", "station", "debris", "stale_dropped"]
MAX_AGE_H = 12


def make_row(doc, now=None):
    now = now or datetime.now(timezone.utc)
    # element-set ages are judged as of generated_utc: the file is checked hours after it was built,
    # and an element set 9.9 days old at generation must not count as stale just because time passed
    bad = check_data.check(doc, now=now, max_age_h=MAX_AGE_H, epoch_at_generation=True)
    if bad:
        raise ValueError("data check failed: " + "; ".join(bad))
    counts = check_data.class_counts(doc)
    return {
        "date": str(doc["generated_utc"])[:10],
        "generated_utc": doc["generated_utc"],
        "catalogue_rows": (doc.get("group_rows") or {}).get("active", ""),
        "objects": len(doc["objects"]),
        "starlink": counts.get("starlink", 0), "active": counts.get("active", 0),
        "station": counts.get("station", 0), "debris": counts.get("debris", 0),
        "stale_dropped": doc.get("stale_dropped", ""),
    }


def append(doc, path, now=None):
    """Return 'written' or 'present'. Raises ValueError if the data is not good enough."""
    row = make_row(doc, now)
    rows = []
    if os.path.exists(path):
        with open(path, newline="") as f:
            rows = list(csv.DictReader(f))
        if rows and list(rows[0].keys()) != HEADER:
            raise ValueError("growth.csv has an unexpected header; not touching it")
    if any(r["date"] == row["date"] for r in rows):
        return "present"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)
    return "written"


def main():
    if len(sys.argv) != 3:
        print(__doc__); return 1
    try:
        with open(sys.argv[1]) as f:
            doc = json.load(f)
        res = append(doc, sys.argv[2])
    except (OSError, ValueError, KeyError) as e:
        print("refused:", e); return 1
    print(f"growth: day {str(doc['generated_utc'])[:10]} {res}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
