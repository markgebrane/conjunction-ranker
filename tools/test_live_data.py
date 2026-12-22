#!/usr/bin/env python3
"""Tests for tools/check_data.py and the stale filter in tools/fetch_live.py. No network, no pytest.

Run:  python tools/test_live_data.py
"""
import copy, json, os, sys, tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_data as C
import fetch_live as F

NOW = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)


def epoch(hours_old):
    return (NOW - timedelta(hours=hours_old)).strftime("%Y-%m-%dT%H:%M:%S.000000")


def obj(i, cls, hours_old=5.0):
    return {"OBJECT_NAME": f"{cls}-{i}", "EPOCH": epoch(hours_old), "MEAN_MOTION": 15.1, "ECCENTRICITY": 0.001,
            "INCLINATION": 53.0, "RA_OF_ASC_NODE": 10.0, "ARG_OF_PERICENTER": 20.0, "MEAN_ANOMALY": 30.0,
            "BSTAR": 1e-4, "NORAD_CAT_ID": {"starlink": 40000, "debris": 50000, "station": 60000}[cls] + i, "cls": cls}


def good_doc():
    objs = [obj(i, "starlink") for i in range(150)] + [obj(i, "debris") for i in range(90)] + [obj(i, "station") for i in range(17)]
    return {"generated_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "CelesTrak GP (public)", "objects": objs}


def test_good_passes():
    assert C.check(good_doc(), now=NOW, max_age_h=1) == []
    print("ok good data passes")


def test_each_problem_is_caught():
    d = good_doc(); d["source"] = "synthetic test data"
    assert any("not CelesTrak" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"] = d["objects"][:100]
    assert any("only 100 objects" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"] = [o for o in d["objects"] if o["cls"] != "debris"]
    assert any("class debris" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"][3]["EPOCH"] = epoch(24 * 12)       # 12 days old
    assert any("older than 10 days" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"][4]["NORAD_CAT_ID"] = d["objects"][5]["NORAD_CAT_ID"]
    assert any("duplicate NORAD id" in b for b in C.check(d, now=NOW))
    d = good_doc(); del d["objects"][6]["BSTAR"]
    assert any("missing fields" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"][7]["EPOCH"] = "not a date"
    assert any("bad epoch" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["generated_utc"] = (NOW - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert C.check(d, now=NOW) == [] and any("old (limit" in b for b in C.check(d, now=NOW, max_age_h=1))
    d = good_doc(); d["generated_utc"] = (NOW + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert any("in the future" in b for b in C.check(d, now=NOW))
    assert C.check({"objects": "x"}, now=NOW) == ["no 'objects' list"]
    assert C.check([], now=NOW) == ["no 'objects' list"]
    print("ok every kind of bad file is caught")


def fake_rows(group, n, base, hours_old_fn):
    rows = []
    for k in range(n):
        r = {h: "1" for h in F.FIELDS}
        r.update(OBJECT_NAME=f"{group}-{k}", OBJECT_ID="2000-001A", EPOCH=epoch(hours_old_fn(k)), MEAN_MOTION="15.1",
                 ECCENTRICITY="0.001", INCLINATION="53", RA_OF_ASC_NODE="10", ARG_OF_PERICENTER="20", MEAN_ANOMALY="30",
                 EPHEMERIS_TYPE="0", CLASSIFICATION_TYPE="U", NORAD_CAT_ID=str(base + k), ELEMENT_SET_NO="999",
                 REV_AT_EPOCH="5", BSTAR="0.0001", MEAN_MOTION_DOT="0.00001", MEAN_MOTION_DDOT="0")
        rows.append(r)
    return rows


SIZES = {"stations": (30, 25000), "starlink": (9000, 44000), "cosmos-1408-debris": (500, 49000),
         "iridium-33-debris": (300, 24900), "cosmos-2251-debris": (800, 34000), "fengyun-1c-debris": (2900, 29000)}


def run_main(get, out, ids="/nonexistent.json"):
    F.PAUSE_S = 0
    F.get = get
    sys.argv = ["fetch_live.py", "--out", out, "--ids", ids]
    F.main()


def test_fetch_drops_stale_and_writes():
    tmp = tempfile.mkdtemp(); out = os.path.join(tmp, "sats.json")

    def get(group):
        n, base = SIZES[group]
        # every 4th element set is 15 days old, the rest are fresh
        return fake_rows(group, n, base, lambda k: 24 * 15 if k % 4 == 0 else 6)

    run_main(get, out)
    d = json.load(open(out))
    assert C.check(d) == [], C.check(d)
    assert d["stale_dropped"] > 0
    assert all(C.epoch_age_days(o, datetime.now(timezone.utc)) <= C.MAX_EPOCH_AGE_D for o in d["objects"])
    print(f"ok fetch writes a checked file, dropped {d['stale_dropped']} stale rows, kept {len(d['objects'])} objects")
    return out


def test_failed_check_keeps_old_file():
    tmp = tempfile.mkdtemp(); out = os.path.join(tmp, "sats.json")
    open(out, "w").write('{"old": true}')
    # every element set is 20 days old: all dropped, check must refuse and the old file must stay
    def get(group):
        n, base = SIZES[group]
        return fake_rows(group, n, base, lambda k: 24 * 20)
    try:
        run_main(get, out); raise SystemExit("should have refused")
    except RuntimeError as e:
        assert "data check failed" in str(e), e
    assert open(out).read() == '{"old": true}'
    print("ok a failing check refuses to write and leaves the old file")

    def boom(group): raise RuntimeError("HTTP 503")
    try:
        run_main(boom, out); raise SystemExit("should have raised")
    except RuntimeError as e:
        assert "503" in str(e)
    assert open(out).read() == '{"old": true}'
    print("ok an HTTP error leaves the old file")


if __name__ == "__main__":
    test_good_passes()
    test_each_problem_is_caught()
    test_fetch_drops_stale_and_writes()
    test_failed_check_keeps_old_file()
    print("ALL OK")
