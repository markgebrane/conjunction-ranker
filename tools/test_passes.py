#!/usr/bin/env python3
"""Tests for tools/build_passes.py. Run:  python tools/test_passes.py   (needs numpy, scipy, sgp4)

The main test compares the job with an independent brute-force search (every pair, fixed grid,
dense refinement around each local minimum) on a small, dense set of orbits."""
import json, os, sys, copy
from datetime import datetime, timezone, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_passes as B
from sgp4.api import Satrec, SatrecArray, jday
from sgp4 import omm

T0 = datetime(2026, 12, 23, 6, 0, 0, tzinfo=timezone.utc)
MU, RE = 398600.4418, 6378.137


def mm_for_alt(alt):
    a = RE + alt
    return 86400.0 / (2 * np.pi) * np.sqrt(MU / a ** 3)


def make_obj(k, alt, inc, raan, ma, ecc=0.0002, argp=30.0):
    return {"OBJECT_NAME": f"T-{k}", "OBJECT_ID": "2020-001A", "EPOCH": (T0 - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000000"),
            "MEAN_MOTION": mm_for_alt(alt), "ECCENTRICITY": ecc, "INCLINATION": inc, "RA_OF_ASC_NODE": raan,
            "ARG_OF_PERICENTER": argp, "MEAN_ANOMALY": ma, "NORAD_CAT_ID": 90000 + k, "BSTAR": 1e-4,
            "MEAN_MOTION_DOT": 1e-6, "MEAN_MOTION_DDOT": 0.0, "cls": "active"}


def brute_force(doc, hours, max_miss):
    """Independent search: 4 s grid for every pair, then 0.1 s refinement around each local minimum."""
    sats, keep = B.load_satrecs(doc["objects"])
    n = len(sats); arr = SatrecArray(sats)
    jd0, fr0 = jday(T0.year, T0.month, T0.day, T0.hour, T0.minute, T0.second)
    grid = 4.0; ns = int(hours * 3600 / grid) + 1
    ia, ib = np.triu_indices(n, 1)
    D = np.empty((ns, len(ia)), dtype=np.float32)
    for c0 in range(0, ns, 200):
        ks = np.arange(c0, min(ns, c0 + 200))
        e, r, v = arr.sgp4(np.full(len(ks), jd0), fr0 + ks * grid / 86400.0)
        for q in range(len(ks)):
            p = r[:, q, :]
            D[ks[q]] = np.linalg.norm(p[ib] - p[ia], axis=1)
    lim = (max_miss ** 2 + (15.5 * grid / 2) ** 2) ** 0.5 + 5
    out = {}
    for m in np.flatnonzero((D.min(axis=0) < lim)):
        d = D[:, m]
        mins = np.flatnonzero((d[1:-1] <= d[:-2]) & (d[1:-1] <= d[2:]) & (d[1:-1] < lim)) + 1
        for k in mins:
            best = None
            for tt in np.arange(k * grid - grid, k * grid + grid + 1e-9, 0.1):
                fr = fr0 + tt / 86400.0
                ea, ra, va = sats[ia[m]].sgp4(jd0, fr); eb, rb, vb = sats[ib[m]].sgp4(jd0, fr)
                if ea or eb:
                    continue
                dd = float(np.linalg.norm(np.array(rb) - np.array(ra)))
                if best is None or dd < best[0]:
                    best = (dd, tt, float(np.linalg.norm(np.array(vb) - np.array(va))))
            if best:                                    # second, finer stage around the best 0.1 s point
                for tt in np.arange(best[1] - 0.1, best[1] + 0.1 + 1e-9, 0.005):
                    fr = fr0 + tt / 86400.0
                    ea, ra, va = sats[ia[m]].sgp4(jd0, fr); eb, rb, vb = sats[ib[m]].sgp4(jd0, fr)
                    if ea or eb:
                        continue
                    dd = float(np.linalg.norm(np.array(rb) - np.array(ra)))
                    if dd < best[0]:
                        best = (dd, tt, float(np.linalg.norm(np.array(vb) - np.array(va))))
            if best and best[0] <= max_miss and best[2] >= B.MIN_VREL_KMS and 0 <= best[1] <= hours * 3600:
                key = (int(doc["objects"][keep[ia[m]]]["NORAD_CAT_ID"]), int(doc["objects"][keep[ib[m]]]["NORAD_CAT_ID"]))
                if key not in out or best[0] < out[key][0]:
                    out[key] = best
    return out


def pairs_from_output(out):
    seen = {}
    for oid, lst in out["p"].items():
        for other, tca, d, vrel in lst:
            key = tuple(sorted((int(oid), int(other))))
            seen[key] = (d, tca - T0.timestamp(), vrel)
    return seen


def test_against_brute_force():
    rng = np.random.default_rng(3)
    objs = [make_obj(k, rng.uniform(530, 560), rng.choice([53.0, 70.0, 97.6, 43.0]), rng.uniform(0, 360), rng.uniform(0, 360))
            for k in range(300)]
    doc = {"generated_utc": T0.strftime("%Y-%m-%dT%H:%M:%SZ"), "objects": objs}
    hours, max_miss = 4.0, 25.0
    out = B.build(doc, hours=hours, step=20.0, t0=T0, max_miss=max_miss, top_k=10 ** 6, log=lambda *_: None)
    mine = pairs_from_output(out)
    truth = brute_force(doc, hours, max_miss)
    truth = {tuple(sorted(k)): v for k, v in truth.items()}
    edge = 0.05       # km: a pass this close to the cut-off may fall either side of it
    missing = [k for k in truth if k not in mine and truth[k][0] < max_miss - edge]
    extra = [k for k in mine if k not in truth and mine[k][0] < max_miss - edge]
    print(f"brute force {len(truth)} passes, job {len(mine)}; missing {len(missing)}, extra {len(extra)}")
    assert len(truth) >= 30, "test set too sparse to mean anything"
    assert not missing, f"job missed {len(missing)} of {len(truth)} passes, e.g. {missing[:3]}"
    assert not extra, f"job lists {len(extra)} passes the brute force does not, e.g. {extra[:3]}"
    both = [k for k in truth if k in mine]
    dd = max(abs(mine[k][0] - truth[k][0]) for k in both)
    dt = max(abs(mine[k][1] - truth[k][1]) for k in both)
    print(f"largest miss-distance difference {dd:.3f} km, largest time difference {dt:.2f} s")
    assert dd < 0.02 and dt < 0.5
    print("ok matches an independent brute-force search")


def test_comoving_not_listed():
    base = make_obj(0, 540, 53.0, 100.0, 10.0)
    twin = make_obj(1, 540, 53.0, 100.0, 10.03)           # a few km behind on the same orbit: moves together
    cross = make_obj(2, 540, 97.6, 100.0, 10.0)
    far = make_obj(3, 800, 30.0, 250.0, 200.0)
    doc = {"generated_utc": T0.strftime("%Y-%m-%dT%H:%M:%SZ"), "objects": [base, twin, cross, far]}
    out = B.build(doc, hours=3.0, step=20.0, t0=T0, max_miss=25.0, top_k=10, log=lambda *_: None)
    assert out["comoving_pairs"] >= 1 and out["co"].get(str(base["NORAD_CAT_ID"])) == 1, out["co"]
    for oid, lst in out["p"].items():
        for row in lst:
            assert {int(oid), row[0]} != {base["NORAD_CAT_ID"], twin["NORAD_CAT_ID"]}, "co-moving pair was listed"
    print("ok objects that move together are counted, not listed")


def good_doc():
    now = datetime.now(timezone.utc)
    t0 = now.replace(microsecond=0)
    return {"generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "t0_utc": t0.strftime("%Y-%m-%dT%H:%M:%SZ"), "window_h": 24,
            "max_miss_km": 5.0, "top_k": 6, "objects": 1000, "pairs": 3, "co": {},
            "p": {"1": [[2, int(t0.timestamp()) + 600, 2.5, 7.1]], "2": [[1, int(t0.timestamp()) + 600, 2.5, 7.1]]}}


def test_check():
    assert B.check(good_doc(), n_sats=1000) == []
    d = good_doc(); d["pairs"] = 0
    assert B.check(d, n_sats=1000)
    d = good_doc(); d["objects"] = 500
    assert B.check(d, n_sats=1000)
    d = good_doc(); d["p"]["1"][0][2] = 9.0                       # beyond max_miss_km
    assert B.check(d, n_sats=1000)
    d = good_doc(); d["p"]["1"][0][1] += 10 ** 6                  # outside the window
    assert B.check(d, n_sats=1000)
    d = good_doc(); d["generated_utc"] = (datetime.now(timezone.utc) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert B.check(d, n_sats=1000)
    d = good_doc(); d["pairs"] = 100
    assert B.check(d, n_sats=1000, previous={"pairs": 1000})      # fell by 90 %
    assert B.check(d, n_sats=1000, previous={"pairs": 150}) == []
    d = good_doc(); del d["p"]
    assert B.check(d)
    print("ok bad files are refused")


if __name__ == "__main__":
    test_check()
    test_comoving_not_listed()
    test_against_brute_force()
    print("ALL OK")
