"""Daily snapshot of CelesTrak orbital data (OMM/JSON), one gzip file per group per UTC day.

Run once a day. Skips groups already saved today, exits 1 if any group failed.
CelesTrak asks users not to poll the same data more than every couple of hours: once a day is fine.
"""
import datetime as dt
import gzip
import json
import pathlib
import sys
import time

import requests

URL = "https://celestrak.org/NORAD/elements/gp.php"
OUT = pathlib.Path("data/raw")
# a busy LEO shell plus four well-known debris clouds: a natural "who hits what" screening set
GROUPS = ["starlink", "cosmos-2251-debris", "iridium-33-debris", "fengyun-1c-debris", "cosmos-1408-debris"]
HEADERS = {"User-Agent": "conjunction-ranker (student project, daily snapshot)"}


def fetch(group: str) -> list:
    r = requests.get(URL, params={"GROUP": group, "FORMAT": "json"}, headers=HEADERS, timeout=60)
    r.raise_for_status()
    data = r.json()  # CelesTrak answers 200 with plain text for an unknown group, which fails here
    if not isinstance(data, list) or not data:
        raise ValueError("empty or unexpected response")
    return data


def main() -> int:
    day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    folder = OUT / day
    folder.mkdir(parents=True, exist_ok=True)
    failed = []
    for group in GROUPS:
        path = folder / f"{group}.json.gz"
        if path.exists():
            continue
        try:
            data = fetch(group)
        except Exception as exc:  # keep going: one bad group should not lose the others
            print(f"FAILED {group}: {exc}", file=sys.stderr)
            failed.append(group)
            continue
        with gzip.open(path, "wt") as f:
            json.dump(data, f, separators=(",", ":"))
        print(f"saved {group}: {len(data)} objects")
        time.sleep(2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
