#!/usr/bin/env python3
"""Tests for tools/append_elsets.py. Run:  python tools/test_elsets.py   (needs pyarrow)"""
import copy, hashlib, json, os, shutil, subprocess, sys, tempfile
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import append_elsets as A
import pyarrow.parquet as pq

NOW = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)


def obj(i, epoch_h_ago, **kw):
    ep = NOW - timedelta(hours=epoch_h_ago)
    o = {"OBJECT_NAME": f"SAT-{i}", "OBJECT_ID": "2020-001A", "EPOCH": ep.strftime("%Y-%m-%dT%H:%M:%S.%f"), "MEAN_MOTION": 15.1,
         "ECCENTRICITY": 0.001, "INCLINATION": 53.0, "RA_OF_ASC_NODE": 10.0, "ARG_OF_PERICENTER": 20.0, "MEAN_ANOMALY": 30.0,
         "NORAD_CAT_ID": 1000 + i, "BSTAR": 1e-4, "MEAN_MOTION_DOT": 1e-5, "MEAN_MOTION_DDOT": 0.0, "cls": "active"}
    o.update(kw)
    return o


def doc_at(t, objects):
    return {"generated_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "CelesTrak GP (public)", "objects": objects}


def rows(path):
    return pq.read_table(path).to_pylist()


def fresh():
    d = tempfile.mkdtemp()
    return d, os.path.join(d, "seen"), os.path.join(d, "out")


def test_first_run_and_schema():
    d, seen, out = fresh()
    objs = [obj(i, 2 + i) for i in range(5)] + [obj(100, 5, NORAD_CAT_ID=100367, cls="debris")]
    n = A.append(doc_at(NOW, objs), seen, out, now=NOW)
    assert n == 6, n
    f = os.path.join(out, "elsets-2026-12-23.parquet")
    t = pq.read_table(f)
    assert t.schema.field("norad_id").type == "int64" and str(t.schema.field("epoch").type) == "timestamp[us, tz=UTC]"
    assert list(t.column("norad_id").to_pylist()) .count(100367) == 1, "six-digit id lost"
    ep = t.column("epoch").cast("int64").to_pylist()
    assert ep == sorted(ep), "rows are not sorted by epoch"
    m = json.load(open(os.path.join(out, "elsets-2026-12-23.manifest.json")))
    assert m["rows"] == 6 and m["sha256"] == hashlib.sha256(open(f, "rb").read()).hexdigest()
    assert m["classes"] == {"active": 5, "debris": 1} and len(m["snapshots"]) == 1
    print("ok first run writes a sorted, typed file with a matching manifest")


def test_dedupe_same_day_and_next_day():
    d, seen, out = fresh()
    base = [obj(i, 3 + i) for i in range(4)]
    A.append(doc_at(NOW, base), seen, out, now=NOW)
    shutil.copytree(out, seen); shutil.rmtree(out)
    assert A.append(doc_at(NOW + timedelta(hours=3), base), seen, out, now=NOW + timedelta(hours=3)) == 0
    assert not os.path.exists(out), "wrote files although nothing was new"
    # 3 hours later: two objects have a new element set, two are unchanged
    later = NOW + timedelta(hours=3)
    objs = [base[0], base[1], obj(2, 1, EPOCH=(later - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%f")),
            obj(3, 1, EPOCH=(later - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.%f"))]
    assert A.append(doc_at(later, objs), seen, out, now=later) == 2
    t = rows(os.path.join(out, "elsets-2026-12-23.parquet"))
    assert len(t) == 6, len(t)                                          # 4 old + 2 new, in the same day file
    m = json.load(open(os.path.join(out, "elsets-2026-12-23.manifest.json")))
    assert m["rows"] == 6 and [s["new_rows"] for s in m["snapshots"]] == [4, 2], m["snapshots"]
    # next day: the old rows reappear in the input (10 day window) and must not be written again
    shutil.rmtree(seen); shutil.copytree(out, seen); shutil.rmtree(out)
    nd = NOW + timedelta(days=1)
    objs2 = objs + [obj(9, 1, EPOCH=(nd - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%f"))]
    assert A.append(doc_at(nd, objs2), seen, out, now=nd) == 1
    t2 = rows(os.path.join(out, "elsets-2026-12-24.parquet"))
    assert len(t2) == 1 and t2[0]["norad_id"] == 1009
    print("ok each element set is stored once, across runs and across days")


def test_quality_flags():
    d, seen, out = fresh()
    objs = [obj(1, 2, EPOCH=(NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.%f")),      # future epoch
            obj(2, 2, MEAN_MOTION=16.6),                                                        # perigee below 150 km
            obj(3, 2, BSTAR=0.5),                                                               # extreme drag term
            obj(4, 2, ECCENTRICITY=1.2),                                                        # invalid
            obj(5, 2)]                                                                          # clean
    A.append(doc_at(NOW, objs), seen, out, now=NOW)
    by = {r["norad_id"]: r["qc_flags"] for r in rows(os.path.join(out, "elsets-2026-12-23.parquet"))}
    assert by[1001] == "future_epoch" and by[1002] == "low_perigee" and by[1003] == "bstar_extreme" and "invalid_elements" in by[1004] and by[1005] == "", by
    assert len(by) == 5, "flagged rows must be kept"
    print("ok suspicious rows are flagged and kept, clean rows have no flag")


def test_refusals():
    d, seen, out = fresh()
    for bad, why in [(doc_at(NOW - timedelta(hours=9), [obj(1, 2)]), "stale"), (doc_at(NOW + timedelta(hours=2), [obj(1, 2)]), "future"),
                     ({"generated_utc": "2026-12-23T10:00:00Z", "objects": []}, "empty"), ({"objects": [obj(1, 2)]}, "no timestamp")]:
        try:
            A.append(bad, seen, out, max_age_h=6.0, now=NOW)
        except (ValueError, KeyError):
            continue
        raise AssertionError("accepted a bad input: " + why)
    assert not os.path.exists(out)
    # an unreadable row is skipped, the rest is stored
    objs = [obj(1, 2), {"OBJECT_NAME": "BROKEN"}, obj(2, 3)]
    assert A.append(doc_at(NOW, objs), seen, out, now=NOW) == 2
    print("ok stale, future, empty and undated inputs are refused; unreadable rows are skipped")


def test_cli():
    d, seen, out = fresh()
    p = os.path.join(d, "sats.json")
    json.dump(doc_at(datetime.now(timezone.utc), [obj(1, 2)]), open(p, "w"))
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "append_elsets.py"), p, "--seen", seen, "--out", out],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "new rows: 1" in r.stdout, (r.stdout, r.stderr)
    json.dump(doc_at(datetime.now(timezone.utc) - timedelta(hours=12), [obj(2, 2)]), open(p, "w"))
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "append_elsets.py"), p, "--seen", seen, "--out", out],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "refused" in r.stderr
    print("ok command line: exit 0 with the row count, exit 1 when refused")


if __name__ == "__main__":
    test_first_run_and_schema()
    test_dedupe_same_day_and_next_day()
    test_quality_flags()
    test_refusals()
    test_cli()
    print("ALL OK")
