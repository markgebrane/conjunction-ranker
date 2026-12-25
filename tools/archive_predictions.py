#!/usr/bin/env python3
"""Archive the close-approach predictions of one live-data run, so they can be checked later.

Input is the two files of one run: docs/data/passes.json (the predictions) and docs/data/sats.json
(the public CelesTrak element sets they were computed from). Output is one small Parquet file per
run, named by the start time of its prediction window:

    pred-YYYYMMDDTHHMMSSZ.parquet

One row per pass (a pair of objects counted once, not once per object):
    a, b            NORAD ids, a < b
    tca             predicted time of closest approach (seconds since 1970, UTC)
    t0              start of the prediction window = when the prediction was made (seconds since 1970)
    miss_km         predicted miss distance
    vrel_kms        predicted relative speed
    epoch_a/_b      epoch of the element set each object was predicted from (seconds since 1970, 0 = unknown)
    cls_a/_b        class of each object (starlink, active, debris, ...)
    trunc           true when either object's list was full (top_k passes): its other passes may be missing

Limit: the passes job keeps only the closest pass of each pair in a window. A pair that meets twice in
24 h shows one of its two passes in a given run, and a later run can swap it for a closer one.

Why: the same pass is predicted again by every run that follows, at shorter and shorter lead time,
and element sets keep arriving. tools/evaluate_predictions.py uses the archive to measure how a
prediction changes with lead time and how it compares with a later, better estimate.

The file holds only public CelesTrak-derived data. It is published (if at all) as a release asset,
never committed to the repository.

Run:  python tools/archive_predictions.py docs/data/passes.json docs/data/sats.json --out out/
Needs pyarrow. Exit code 0 = fine (also when there was nothing to write), 1 = refused.
"""
import argparse, json, os, sys
from datetime import datetime, timezone

SCHEMA_VERSION = 1


def parse_utc(s):
    d = datetime.fromisoformat(str(s).replace("Z", ""))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def build_rows(passes, sats):
    """Returns (rows, problems). rows is a list of dicts; problems is a list of reasons to refuse."""
    problems = []
    for k in ("t0_utc", "p", "sats_generated_utc"):
        if k not in passes:
            problems.append(f"passes file has no {k}")
    if not isinstance(sats, dict) or not isinstance(sats.get("objects"), list):
        problems.append("sats file has no objects")
    if problems:
        return [], problems
    if str(passes["sats_generated_utc"]) != str(sats.get("generated_utc")):
        return [], [f"passes were computed from sats generated {passes['sats_generated_utc']}, "
                    f"but the sats file is from {sats.get('generated_utc')}"]
    epochs, classes = {}, {}
    for o in sats["objects"]:
        try:
            oid = int(o["NORAD_CAT_ID"])
        except Exception:
            continue
        classes[oid] = str(o.get("cls", ""))
        try:
            epochs[oid] = int(round(parse_utc(o["EPOCH"]).timestamp()))
        except Exception:
            pass
    top_k = int(passes.get("top_k", 6))
    t0 = int(round(parse_utc(passes["t0_utc"]).timestamp()))
    full = {int(k) for k, v in passes["p"].items() if len(v) >= top_k}
    seen = {}
    for oid, lst in passes["p"].items():
        oid = int(oid)
        for other, tca, d, vrel in lst:
            a, b = (oid, int(other)) if oid < int(other) else (int(other), oid)
            key = (a, b, int(tca))
            if key in seen:
                continue
            seen[key] = {"a": a, "b": b, "tca": int(tca), "t0": t0, "miss_km": float(d), "vrel_kms": float(vrel),
                         "epoch_a": epochs.get(a, 0), "epoch_b": epochs.get(b, 0),
                         "cls_a": classes.get(a, ""), "cls_b": classes.get(b, ""),
                         "trunc": (a in full) or (b in full)}
    rows = sorted(seen.values(), key=lambda r: (r["tca"], r["a"], r["b"]))
    return rows, []


def write(rows, passes, sats, out_dir):
    import pyarrow as pa
    import pyarrow.parquet as pq
    schema = pa.schema([
        ("a", pa.int64()), ("b", pa.int64()), ("tca", pa.int64()), ("t0", pa.int64()),
        ("miss_km", pa.float32()), ("vrel_kms", pa.float32()), ("epoch_a", pa.int64()), ("epoch_b", pa.int64()),
        ("cls_a", pa.dictionary(pa.int8(), pa.string())), ("cls_b", pa.dictionary(pa.int8(), pa.string())),
        ("trunc", pa.bool_())])
    cols = {k: [r[k] for r in rows] for k in ("a", "b", "tca", "t0", "miss_km", "vrel_kms", "epoch_a", "epoch_b", "trunc")}
    cols["cls_a"] = pa.array([r["cls_a"] for r in rows]).dictionary_encode().cast(schema.field("cls_a").type)
    cols["cls_b"] = pa.array([r["cls_b"] for r in rows]).dictionary_encode().cast(schema.field("cls_b").type)
    table = pa.Table.from_pydict(cols, schema=schema)
    meta = {"schema_version": str(SCHEMA_VERSION), "t0_utc": str(passes["t0_utc"]),
            "passes_generated_utc": str(passes.get("generated_utc", "")), "sats_generated_utc": str(sats.get("generated_utc", "")),
            "window_h": str(passes.get("window_h", "")), "max_miss_km": str(passes.get("max_miss_km", "")),
            "top_k": str(passes.get("top_k", "")), "objects": str(passes.get("objects", "")),
            "source": "CelesTrak GP (public)"}
    table = table.replace_schema_metadata(meta)
    name = "pred-" + parse_utc(passes["t0_utc"]).strftime("%Y%m%dT%H%M%SZ") + ".parquet"
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name)
    tmp = path + ".tmp"
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, path)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("passes"); ap.add_argument("sats"); ap.add_argument("--out", default="out")
    a = ap.parse_args()
    passes = json.load(open(a.passes)); sats = json.load(open(a.sats))
    rows, problems = build_rows(passes, sats)
    if problems:
        print("refused:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    if not rows:
        print("archived 0 predictions (nothing to write)")
        return 0
    path = write(rows, passes, sats, a.out)
    print(f"archived {len(rows)} predictions to {path} ({os.path.getsize(path) / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
