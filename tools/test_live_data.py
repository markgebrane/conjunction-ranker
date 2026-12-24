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
            "BSTAR": 1e-4, "MEAN_MOTION_DOT": 1e-5, "MEAN_MOTION_DDOT": 0.0,
            "NORAD_CAT_ID": {"starlink": 100000, "active": 200000, "debris": 300000, "station": 400000, "rocket": 500000, "analyst": 600000}[cls] + i, "cls": cls}


def good_doc(n_star=9500, n_active=3400):
    objs = ([obj(i, "starlink") for i in range(n_star)] + [obj(i, "active") for i in range(n_active)]
            + [obj(i, "debris") for i in range(6000)] + [obj(i, "station") for i in range(17)]
            + [obj(i, "rocket") for i in range(1500)] + [obj(i, "analyst") for i in range(400)])
    return {"generated_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "CelesTrak GP (public)", "objects": objs}


def test_good_passes():
    assert C.check(good_doc(), now=NOW, max_age_h=1) == []
    print("ok good data passes")


def test_each_problem_is_caught():
    d = good_doc(); d["source"] = "synthetic test data"
    assert any("not CelesTrak" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"] = d["objects"][:100]
    assert any("only 100 objects" in b for b in C.check(d, now=NOW))
    d = good_doc(n_active=500)
    assert any("class active" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"] = [o for o in d["objects"] if o["cls"] != "debris"]
    assert any("class debris" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"] = [o for o in d["objects"] if o["cls"] != "rocket"]
    assert any("class rocket" in b for b in C.check(d, now=NOW))
    d["failed_groups"] = ["rocket"]
    assert not any("class rocket" in b for b in C.check(d, now=NOW))
    d = good_doc(); d["objects"] = [o for o in d["objects"] if o["cls"] != "analyst"]
    assert any("class analyst" in b for b in C.check(d, now=NOW))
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
        if group == "active" and k % 10 < 7:
            name = f"STARLINK-{k}"
        elif group == "debris":
            name = f"FRAGMENT {k} DEB" if k % 500 else f"DEBUT-{k}"   # every 500th name has DEB but is not debris
        elif group == "rocket":
            name = f"SL-8 R/B {k}" if k % 10 else f"SL-8 R/B {k} DEB"  # every 10th is a fragment of a rocket body
        elif group == "analyst":
            name = f"OBJECT {k}"
        else:
            name = f"{group}-{k}"
        r.update(OBJECT_NAME=name, OBJECT_ID="2000-001A", EPOCH=epoch(hours_old_fn(k)), MEAN_MOTION="15.1",
                 ECCENTRICITY="0.001", INCLINATION="53", RA_OF_ASC_NODE="10", ARG_OF_PERICENTER="20", MEAN_ANOMALY="30",
                 NORAD_CAT_ID=str(base + k), BSTAR="0.0001", MEAN_MOTION_DOT="0.00001", MEAN_MOTION_DDOT="0")
        rows.append(r)
    return rows


# the station ids (25000..25029) also appear at the start of the active list, as the real ISS does
# debris ids start at 101000, so they are six digits, as the newest real objects are
SIZES = {"stations": (30, 25000), "active": (17000, 25000), "debris": (10300, 101000),
         "rocket": (2400, 150000), "analyst": (580, 180000)}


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
    ids = [o["NORAD_CAT_ID"] for o in d["objects"]]
    assert len(ids) == len(set(ids)), "an object appears twice"
    cls = {o["NORAD_CAT_ID"]: o["cls"] for o in d["objects"]}
    assert all(cls[i] == "station" for i in range(25000, 25030) if i in cls), "stations must stay stations"
    assert d["counts"] == C.class_counts(d) and d["group_rows"]["active"] == 17000
    deb = [o for o in d["objects"] if o["cls"] == "debris"]
    assert len(deb) >= 5000 and all(" DEB" in o["OBJECT_NAME"] for o in deb), "only real debris names are kept"
    assert not any(o["OBJECT_NAME"].startswith("DEBUT") for o in d["objects"]), "a name that merely contains DEB leaked in"
    assert d["group_rows"]["debris"] == 10300 - len(range(0, 10300, 500)), d["group_rows"]
    assert any(o["NORAD_CAT_ID"] >= 100000 for o in deb), "six-digit catalogue numbers must survive"
    assert all(isinstance(o["NORAD_CAT_ID"], int) for o in d["objects"])
    rb = [o for o in d["objects"] if o["cls"] == "rocket"]
    assert rb and all("R/B" in o["OBJECT_NAME"] and " DEB" not in o["OBJECT_NAME"] for o in rb), "rocket class must hold rocket bodies only"
    assert d["group_rows"]["rocket"] == 2400 - len(range(0, 2400, 10)), d["group_rows"]
    assert any(o["cls"] == "analyst" for o in d["objects"]) and d["failed_groups"] == []
    assert set(d["objects"][0]) == set(F.FIELDS) | {"cls"}, "only the needed fields are written"
    print(f"ok fetch writes a checked file: {d['counts']}, dropped {d['stale_dropped']} stale rows, "
          f"{os.path.getsize(out) / 1e6:.1f} MB")
    return out


def test_optional_groups_fail_softly():
    tmp = tempfile.mkdtemp(); out = os.path.join(tmp, "sats.json")
    calls = []

    def get(group):
        calls.append(group)
        if group == "rocket":
            raise RuntimeError("HTTP 403")
        n, base = SIZES[group]
        return fake_rows(group, n, base, lambda k: 6)

    run_main(get, out)
    d = json.load(open(out))
    assert d["failed_groups"] == ["rocket", "analyst"] and "analyst" not in calls, calls   # analyst was not requested, so it is listed as missing too   # no further request after a failure
    assert C.check(d) == [] and not any(o["cls"] in ("rocket", "analyst") for o in d["objects"])
    # the missing class must not trip the drop check against a file that had it
    old = good_doc(); old["objects"] += [dict(old["objects"][0], cls="rocket", NORAD_CAT_ID=900000 + i) for i in range(2000)]
    assert C.compare_previous(d, old) == [], C.compare_previous(d, old)
    d2 = dict(d, failed_groups=[])                                   # same file, but claiming nothing failed
    assert any("class rocket fell" in b for b in C.compare_previous(d2, old))
    # a core list failing is still fatal
    def get2(group):
        if group == "active":
            raise RuntimeError("HTTP 503")
        n, base = SIZES[group]
        return fake_rows(group, n, base, lambda k: 6)
    try:
        run_main(get2, out); raise SystemExit("should have raised")
    except RuntimeError as e:
        assert "503" in str(e)
    print("ok a failing optional list is skipped (no more requests, no false drop alarm); a core list failing is fatal")


def test_recheck_of_a_stored_copy():
    # an element set 9.9 days old when the file was written is 10.1 days old five hours later
    d = good_doc(); d["generated_utc"] = (NOW - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    d["objects"][0]["EPOCH"] = (NOW - timedelta(hours=5) - timedelta(days=9.9)).strftime("%Y-%m-%dT%H:%M:%S.%f")
    assert any("older than" in b for b in C.check(d, now=NOW))
    assert C.check(d, now=NOW, epoch_at_generation=True) == []
    d["objects"][0]["EPOCH"] = (NOW - timedelta(hours=5) - timedelta(days=10.5)).strftime("%Y-%m-%dT%H:%M:%S.%f")
    assert any("older than" in b for b in C.check(d, now=NOW, epoch_at_generation=True)), "a really stale set must still fail"
    print("ok a stored copy is re-checked as of its own generation time")


def test_previous_comparison():
    new = good_doc(); old = good_doc(n_star=10000, n_active=3500)
    assert C.compare_previous(new, old) == []                       # normal wobble
    short = good_doc(n_star=5000)
    assert any("class starlink fell" in b for b in C.compare_previous(short, old))
    assert any("total fell" in b for b in C.compare_previous(short, old))
    assert C.compare_previous(new, {"objects": []}) == []           # nothing to compare with
    assert C.compare_previous(new, "garbage") == []
    print("ok a big drop against the live file is refused, normal change is not")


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
    test_recheck_of_a_stored_copy()
    test_previous_comparison()
    test_fetch_drops_stale_and_writes()
    test_optional_groups_fail_softly()
    test_failed_check_keeps_old_file()
    print("ALL OK")
