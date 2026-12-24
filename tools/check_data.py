#!/usr/bin/env python3
"""Sanity checks for docs/data/sats.json. Standard library only.

Used by tools/fetch_live.py before it writes the file, and by the workflow on its own to check a
copy downloaded from the live site. Exit code 0 = fine, 1 = problems (printed).

Run:  python tools/check_data.py docs/data/sats.json [--max-age-h 12] [--previous old_sats.json]

The thresholds below match the current list in fetch_live.py: the whole CelesTrak active
catalogue (about 17,000 objects, of which most are Starlink), stations, and every object named
DEB (about 10,000). Rocket bodies and analyst objects are optional; their floors (1,000 and 250, about half of
the first real counts) apply only when the class was fetched. A class listed in
the file's failed_groups was not fetched this time and is skipped by the floors and the drop check. They are floors, about half of today's numbers, so that a half-empty answer
from CelesTrak is refused while normal growth and decay never trip them. With --previous, a drop of more than
MAX_DROP against the file that is currently live is refused too.
"""
import argparse, json, sys
from datetime import datetime, timezone

MIN_TOTAL = 12000
MIN_BY_CLASS = {"starlink": 4000, "active": 2000, "debris": 5000, "station": 5, "rocket": 1000, "analyst": 250}   # about half of the first real counts (2,182 and 545)
MAX_DROP = 0.15          # versus the file that is live now (a real catalogue never shrinks that fast)
MAX_EPOCH_AGE_D = 10.0   # an element set older than this is dropped (probably decayed or lost)
REQUIRED = ("OBJECT_NAME", "EPOCH", "MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE",
            "ARG_OF_PERICENTER", "MEAN_ANOMALY", "BSTAR", "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT",
            "NORAD_CAT_ID", "cls")


def parse_epoch(s):
    """CelesTrak epochs look like 2026-12-22T02:40:19.123456 (UTC, no zone)."""
    d = datetime.fromisoformat(str(s).replace("Z", ""))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def epoch_age_days(obj, now):
    return (now - parse_epoch(obj["EPOCH"])).total_seconds() / 86400.0


def class_counts(doc):
    c = {}
    for o in doc.get("objects", []):
        c[o.get("cls")] = c.get(o.get("cls"), 0) + 1
    return c


def compare_previous(doc, prev, max_drop=MAX_DROP):
    """Problems if the new file is much smaller than the one currently live."""
    bad = []
    if not isinstance(prev, dict) or not isinstance(prev.get("objects"), list):
        return bad                      # nothing usable to compare with
    new_c, old_c = class_counts(doc), class_counts(prev)
    skipped = set(doc.get("failed_groups") or [])
    old_n, new_n = len(prev["objects"]), len(doc.get("objects", []))
    lost = sum(old_c.get(c, 0) for c in skipped)
    if old_n - lost >= 1000 and new_n < (old_n - lost) * (1 - max_drop):
        bad.append(f"total fell from {old_n} to {new_n} (more than {max_drop:.0%})")
    for cls, old in old_c.items():
        if cls in skipped:
            continue
        if old >= 1000 and new_c.get(cls, 0) < old * (1 - max_drop):
            bad.append(f"class {cls} fell from {old} to {new_c.get(cls, 0)} (more than {max_drop:.0%})")
    return bad


def check(doc, now=None, max_age_h=None, epoch_at_generation=False):
    """Return a list of problem strings (empty list = data looks fine).

    epoch_at_generation: judge the element-set ages as of the file's generated_utc instead of now.
    A file that was fine when it was written (an element set 9.9 days old) is a few hours later
    "older than 10 days" only because time has passed; use this to re-check a stored copy."""
    now = now or datetime.now(timezone.utc)
    ref = now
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
    if epoch_at_generation:
        try:
            ref = datetime.strptime(doc["generated_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except Exception:
            pass                       # the bad generated_utc is already reported above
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
            if epoch_age_days(o, ref) > MAX_EPOCH_AGE_D:
                stale += 1
        except Exception:
            malformed += 1
    if malformed:
        bad.append(f"{malformed} objects with missing fields or a bad epoch")
    if stale:
        bad.append(f"{stale} objects have an element set older than {MAX_EPOCH_AGE_D:g} days")
    skipped = set(doc.get("failed_groups") or [])
    for cls, need in MIN_BY_CLASS.items():
        if cls not in skipped and counts.get(cls, 0) < need:
            bad.append(f"class {cls}: {counts.get(cls, 0)} objects (need {need})")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--max-age-h", type=float, default=None)
    ap.add_argument("--epoch-at-generation", action="store_true",
                    help="judge element-set ages as of the file's own generated_utc (for re-checking a stored copy)")
    ap.add_argument("--previous", default=None, help="the file that is live now; refuse a big drop against it")
    a = ap.parse_args()
    with open(a.path) as f:
        doc = json.load(f)
    bad = check(doc, max_age_h=a.max_age_h, epoch_at_generation=a.epoch_at_generation)
    if a.previous:
        try:
            with open(a.previous) as f:
                prev = json.load(f)
            bad += compare_previous(doc, prev)
        except (OSError, ValueError) as e:   # no usable previous file: skip this check, say so
            print(f"note: previous file not used ({e})")
    n = len(doc.get("objects", [])) if isinstance(doc, dict) else 0
    if bad:
        print(f"CHECK FAILED for {a.path} ({n} objects):", file=sys.stderr)
        for b in bad:
            print("  -", b, file=sys.stderr)
        sys.exit(1)
    print(f"check ok: {a.path}, {n} objects {class_counts(doc)}, generated {doc['generated_utc']}")


if __name__ == "__main__":
    main()
