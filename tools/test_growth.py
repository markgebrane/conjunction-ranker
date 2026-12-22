#!/usr/bin/env python3
"""Tests for tools/append_growth.py. No network."""
import csv, os, sys, tempfile
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import append_growth as G, check_data as C
import test_live_data as T

NOW = datetime.now(timezone.utc)

def doc(**kw):
    d = T.good_doc(); d["group_rows"] = {"active": 12345}; d["stale_dropped"] = 7
    d["generated_utc"] = (NOW - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    d.update(kw); return d

def test_all():
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "data", "growth.csv")
        d = doc()
        assert G.append(d, p) == "written"
        assert G.append(d, p) == "present", "same day twice must not add a row"
        rows = list(csv.DictReader(open(p)))
        assert len(rows) == 1 and list(rows[0]) == G.HEADER
        assert rows[0]["catalogue_rows"] == "12345" and int(rows[0]["objects"]) == len(d["objects"])
        # next day adds a row; header written once
        d2 = doc(generated_utc=(NOW + timedelta(days=1) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        import check_data
        assert G.append(d2, p, now=NOW + timedelta(days=1)) == "written"
        txt = open(p).read().splitlines()
        assert len(txt) == 3 and txt[0].startswith("date,"), txt
        # stale file refused
        old = doc(generated_utc=(NOW - timedelta(hours=20)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        try: G.append(old, os.path.join(t, "x.csv")); assert False
        except ValueError: pass
        # bad data refused and nothing created
        bad = doc(); bad["objects"] = bad["objects"][:50]
        q = os.path.join(t, "y.csv")
        try: G.append(bad, q); assert False
        except ValueError: pass
        assert not os.path.exists(q)
        # unexpected header is not touched
        z = os.path.join(t, "z.csv"); open(z, "w").write("a,b\n1,2\n")
        try: G.append(doc(), z); assert False
        except ValueError: pass
        assert open(z).read() == "a,b\n1,2\n"
    print("ok growth: one row per day, refuses stale or bad data, keeps a foreign file untouched")

if __name__ == "__main__":
    test_all(); print("ALL OK")
