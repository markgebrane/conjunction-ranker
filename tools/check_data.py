#!/usr/bin/env python3
"""Sanity checks for docs/data/sats.json. Standard library only.

Used by tools/fetch_live.py before it writes the file, and by the workflow on its own to check a
copy downloaded from the live site. Exit code 0 = fine, 1 = problems (printed).

Run:  python tools/check_data.py docs/data/sats.json [--max-age-h 12]

The thresholds below match the current group list in fetch_live.py (about 260 objects). When the
groups change (step 4, all active satellites), change them here too.
"""
import argparse, json, sys
from datetime import datetime, timezone

MIN_TOTAL = 200
MIN_BY_CLASS = {"starlink": 100, "debris": 40, "station": 5}
MAX_EPOCH_AGE_D = 10.0   # an element set older than this is dropped (probably decayed or lost)
REQUIRED = ("OBJECT_NAME", "EPOCH", "MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE",
            "ARG_OF_PERICENTER", "MEAN_ANOMALY", "BSTAR", "NORAD_CAT_ID", "cls")


def parse_epoch(s):
    """CelesTrak epochs look like 2026-12-22T02:40:19.123456 (UTC, no zone)."""
    d = datetime.fromisoformat(str(s).replace("Z", ""))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def epoch_age_days(obj, now):
    return (now - parse_epoch(obj["EPOCH"])).total_seconds() / 86400.0


def check(doc, now=None, max_age_h=None):
    """Return a list of problem strings (empty list = data looks fine)."""
    now = now or datetime.now(timezone.utc)
    bad = []
    if not isinstance(doc, dict) or not isinstance(doc.get("objects"), list):
        return ["no 'objects' list"]
    if "CelesTrak" not in str(doc.get("source", "")):
        bad.append(f"source is {doc.get('source')!r}, not CelesTrak")
    try:
        gen = datetime.strptime(doc["generated_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        age_h = (now - gen).total_seconds() / 3600.0
        if age_h < -0.1:
            bad.append(f"generated_utc is {-age_h:.1f} h in the future")
        if max_age_h is not None and age_h > max_age_h:
            bad.append(f"data is {age_h:.1f} h old (limit {max_age_h} h)")
    except Exception as e:
        bad.append(f"bad generated_utc: {e}")
    objs = doc["objects"]
    if len(objs) < MIN_TOTAL:
        bad.append(f"only {len(objs)} objects (need {MIN_TOTAL})")
    counts, ids, stale, malformed = {}, set(), 0, 0
    for o in objs:
        if not all(k in o for k in REQUIRED):
            malformed += 1
            continue
        counts[o["cls"]] = counts.get(o["cls"], 0) + 1
        if o["NORAD_CAT_ID"] in ids:
            bad.append(f"duplicate NORAD id {o['NORAD_CAT_ID']}")
        ids.add(o["NORAD_CAT_ID"])
        try:
            if epoch_age_days(o, now) > MAX_EPOCH_AGE_D:
                stale += 1
        except Exception:
            malformed += 1
    if malformed:
        bad.append(f"{malformed} objects with missing fields or a bad epoch")
    if stale:
        bad.append(f"{stale} objects have an element set older than {MAX_EPOCH_AGE_D:g} days")
    for cls, need in MIN_BY_CLASS.items():
        if counts.get(cls, 0) < need:
            bad.append(f"class {cls}: {counts.get(cls, 0)} objects (need {need})")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--max-age-h", type=float, default=None)
    a = ap.parse_args()
    with open(a.path) as f:
        doc = json.load(f)
    bad = check(doc, max_age_h=a.max_age_h)
    n = len(doc.get("objects", [])) if isinstance(doc, dict) else 0
    if bad:
        print(f"CHECK FAILED for {a.path} ({n} objects):", file=sys.stderr)
        for b in bad:
            print("  -", b, file=sys.stderr)
        sys.exit(1)
    print(f"check ok: {a.path}, {n} objects, generated {doc['generated_utc']}")


if __name__ == "__main__":
    main()
