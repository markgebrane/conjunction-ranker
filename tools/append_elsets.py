#!/usr/bin/env python3
"""Append the element sets that are new since the last run to a growing, deduplicated table.

Input is docs/data/sats.json (public CelesTrak element sets, already checked by check_data.py).
Every element set is identified by (NORAD id, epoch). A key that appears in any of the last
days' files (the --seen folder) is not written again, so each element set is stored exactly once,
on the UTC day it was first seen. The result is one Parquet file per day plus a manifest:

    elsets-YYYY-MM-DD.parquet
    elsets-YYYY-MM-DD.manifest.json

The workflow publishes these as GitHub release assets (never committed to the repository).

Why a seen-folder of about 11 days is enough: tools/fetch_live.py drops element sets older than
10 days, so an element set can only reappear within 10 days of its epoch, and it was first seen
on or after its epoch.

Quality flags (column qc_flags, semicolon separated, empty = no flag). Rows are kept and flagged,
never silently dropped, so a "clean" subset is a filter that anyone can reproduce:
  future_epoch      epoch more than 5 minutes after the time the file was generated
  low_perigee       perigee below 150 km (decaying; SGP4 is unreliable there)
  bstar_extreme     |BSTAR| above 0.1
  invalid_elements  eccentricity outside [0, 1) or mean motion not positive

Run:  python tools/append_elsets.py docs/data/sats.json --seen seen/ --out out/ [--max-age-h 6]
Needs pyarrow (pip install pyarrow). Exit code 0 = fine (also when nothing was new), 1 = refused.
Prints "new rows: N". Writes nothing when N is 0.
"""
import argparse, glob, hashlib, json, math, os, sys
from datetime import datetime, timezone, timedelta

SCHEMA_VERSION = 1
MU = 398600.4418
RE = 6378.137
COLUMNS = ["norad_id", "object_name", "object_id", "cls", "epoch", "mean_motion", "eccentricity", "inclination",
           "ra_of_asc_node", "arg_of_pericenter", "mean_anomaly", "bstar", "mean_motion_dot", "mean_motion_ddot",
           "first_seen_utc", "epoch_age_h_at_first_seen", "qc_flags", "source"]
SRC_FIELDS = {"mean_motion": "MEAN_MOTION", "eccentricity": "ECCENTRICITY", "inclination": "INCLINATION",
              "ra_of_asc_node": "RA_OF_ASC_NODE", "arg_of_pericenter": "ARG_OF_PERICENTER", "mean_anomaly": "MEAN_ANOMALY",
              "bstar": "BSTAR", "mean_motion_dot": "MEAN_MOTION_DOT", "mean_motion_ddot": "MEAN_MOTION_DDOT"}


def parse_utc(s):
    d = datetime.fromisoformat(str(s).replace("Z", ""))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def to_us(dt):
    return int(round(dt.timestamp() * 1_000_000))


def qc_flags(o, epoch, generated):
    f = []
    if epoch > generated + timedelta(minutes=5):
        f.append("future_epoch")
    n, e = o["MEAN_MOTION"], o["ECCENTRICITY"]
    if not (n > 0) or not (0 <= e < 1):
        f.append("invalid_elements")
    else:
        a = (MU / (n * 2 * math.pi / 86400.0) ** 2) ** (1.0 / 3.0)
        if a * (1 - e) - RE < 150.0:
            f.append("low_perigee")
    if abs(o["BSTAR"]) > 0.1:
        f.append("bstar_extreme")
    return ";".join(f)


def load_seen_keys(seen_dir, prefix="elsets"):
    import pyarrow.parquet as pq
    keys = set()
    for fn in sorted(glob.glob(os.path.join(seen_dir, prefix + "-*.parquet"))):
        t = pq.read_table(fn, columns=["norad_id", "epoch"])
        ids = t.column("norad_id").to_pylist()
        eps = t.column("epoch").cast("int64").to_pylist()          # microseconds since 1970 (UTC)
        keys.update(zip(ids, eps))
    return keys


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def append(doc, seen_dir, out_dir, max_age_h=6.0, now=None, source="CelesTrak GP (public)", prefix="elsets"):
    """Returns the number of new rows written (0 = nothing written). Raises ValueError if refused."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    now = now or datetime.now(timezone.utc)
    if not isinstance(doc, dict) or not isinstance(doc.get("objects"), list) or not doc["objects"]:
        raise ValueError("no objects in the input")
    generated = parse_utc(doc["generated_utc"])
    if max_age_h is not None and (now - generated).total_seconds() > max_age_h * 3600:
        raise ValueError(f"input is {(now - generated).total_seconds() / 3600:.1f} h old (limit {max_age_h} h)")
    if generated > now + timedelta(minutes=10):
        raise ValueError("input is dated in the future")
    day = generated.strftime("%Y-%m-%d")
    seen = load_seen_keys(seen_dir, prefix) if os.path.isdir(seen_dir) else set()

    rows, dup_in_input = [], set()
    for o in doc["objects"]:
        try:
            epoch = parse_utc(o["EPOCH"])
            key = (int(o["NORAD_CAT_ID"]), to_us(epoch))
            vals = {k: float(o[v]) for k, v in SRC_FIELDS.items()}
        except Exception:
            continue                                   # a row we cannot read is not stored
        if key in seen or key in dup_in_input:
            continue
        dup_in_input.add(key)
        rows.append({"norad_id": key[0], "object_name": str(o.get("OBJECT_NAME", "")), "object_id": str(o.get("OBJECT_ID", "")),
                     "cls": str(o.get("cls", "")), "epoch": epoch, **vals, "first_seen_utc": generated,
                     "epoch_age_h_at_first_seen": round((generated - epoch).total_seconds() / 3600.0, 3),
                     "qc_flags": qc_flags(o, epoch, generated), "source": source})
    if not rows:
        return 0

    schema = pa.schema([
        ("norad_id", pa.int64()), ("object_name", pa.string()), ("object_id", pa.string()), ("cls", pa.string()),
        ("epoch", pa.timestamp("us", tz="UTC")), ("mean_motion", pa.float64()), ("eccentricity", pa.float64()),
        ("inclination", pa.float64()), ("ra_of_asc_node", pa.float64()), ("arg_of_pericenter", pa.float64()),
        ("mean_anomaly", pa.float64()), ("bstar", pa.float64()), ("mean_motion_dot", pa.float64()),
        ("mean_motion_ddot", pa.float64()), ("first_seen_utc", pa.timestamp("us", tz="UTC")),
        ("epoch_age_h_at_first_seen", pa.float64()), ("qc_flags", pa.string()), ("source", pa.string())])
    new = pa.Table.from_pylist(rows, schema=schema)

    name = f"{prefix}-{day}"
    prev_path = os.path.join(seen_dir, name + ".parquet") if os.path.isdir(seen_dir) else None
    table = new
    prev_manifest = {"snapshots": []}
    if prev_path and os.path.exists(prev_path):
        old = pq.read_table(prev_path).cast(schema)
        table = pa.concat_tables([old, new])
        mp = os.path.join(seen_dir, name + ".manifest.json")
        if os.path.exists(mp):
            try:
                prev_manifest = json.load(open(mp))
            except Exception:
                pass
    table = table.sort_by([("epoch", "ascending"), ("norad_id", "ascending")])

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, name + ".parquet")
    tmp = out_path + ".tmp"
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, out_path)

    flags, classes = {}, {}
    for f in table.column("qc_flags").to_pylist():
        for x in filter(None, f.split(";")):
            flags[x] = flags.get(x, 0) + 1
    for c in table.column("cls").to_pylist():
        classes[c] = classes.get(c, 0) + 1
    ep = table.column("epoch").cast("int64").to_pylist()
    snaps = list(prev_manifest.get("snapshots", [])) + [{"generated_utc": generated.strftime("%Y-%m-%dT%H:%M:%SZ"), "new_rows": len(rows)}]
    manifest = {"schema_version": SCHEMA_VERSION, "file": name + ".parquet", "date": day, "rows": table.num_rows,
                "size_bytes": os.path.getsize(out_path), "sha256": sha256_of(out_path),
                "epoch_min_utc": datetime.fromtimestamp(min(ep) / 1e6, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_max_utc": datetime.fromtimestamp(max(ep) / 1e6, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "classes": classes, "qc_flag_counts": flags, "snapshots": snaps, "columns": COLUMNS,
                "source": source, "key": ["norad_id", "epoch"],
                "note": "Each element set appears once, on the UTC day it was first seen. Rows are flagged, never dropped."}
    with open(os.path.join(out_dir, name + ".manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sats"); ap.add_argument("--seen", default="seen"); ap.add_argument("--out", default="out")
    ap.add_argument("--max-age-h", type=float, default=6.0)
    a = ap.parse_args()
    try:
        n = append(json.load(open(a.sats)), a.seen, a.out, a.max_age_h)
    except ValueError as e:
        print("refused:", e, file=sys.stderr)
        return 1
    print(f"new rows: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
