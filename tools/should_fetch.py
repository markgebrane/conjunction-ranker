"""Decide whether a scheduled/dispatched live-data run may download from CelesTrak.

CelesTrak allows one download per data update (about every 2 h). Two triggers now exist (GitHub's cron
and an external pinger), so a run that comes too soon after the data already live must NOT download.

usage: python tools/should_fetch.py PREVIOUS_SATS_JSON [--min-minutes 120] [--now ISO]
exit 0 = go ahead and download; exit 10 = too soon, skip. A missing/unreadable file means go ahead.
"""
import argparse, json, sys
from datetime import datetime, timezone


def age_minutes(path, now=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            gen = json.load(f)["generated_utc"]
        t = datetime.fromisoformat(gen.replace("Z", "+00:00"))
    except Exception:
        return None
    now = now or datetime.now(timezone.utc)
    return (now - t).total_seconds() / 60.0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("previous")
    ap.add_argument("--min-minutes", type=float, default=120.0)
    ap.add_argument("--now", default=None)
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else None
    age = age_minutes(a.previous, now)
    if age is None:
        print("no readable previous data: fetching")
        return 0
    if age < a.min_minutes:
        print(f"live data is {age:.0f} min old (< {a.min_minutes:.0f}): skipping the CelesTrak download")
        return 10
    print(f"live data is {age:.0f} min old: fetching")
    return 0


if __name__ == "__main__":
    sys.exit(main())
