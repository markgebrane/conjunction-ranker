"""Known-answer test for fit_error.py: plant a mean-motion error in synthetic element-set histories and check the fit recovers it.

Each synthetic history continues one real orbit exactly (using SGP4's own secular rates, zero drag), then every
set gets its own random mean-motion error eps ~ N(0, S) rev/day. Propagating a set of age g forward leaves an
along-track error of about r * 2*pi * eps * g, so the fitted along-track slope must be about 2*pi*S*a_km and the
radial and normal slopes much smaller. Records are written in Space-Track style (strings, space in the epoch).
"""
import datetime as dt
import glob
import gzip
import json
import math
import pathlib
import random
import tempfile

import numpy as np

import fit_error
import screen

SNAP = next(p for p in ["data/raw/2026-12-20", "cr/data/raw/2026-12-20"] if pathlib.Path(p).exists())
S = 2e-5                      # rev/day, planted mean-motion error (1 sigma)
MU = 398600.4418


def synth(n_obj=30, n_sets=40, step_d=0.4, seed=3):
    rng = random.Random(seed)
    recs = [x for x in screen.load(SNAP) if x[0] != "starlink" and x[1]["ECCENTRICITY"] < 0.02 and 14.0 < float(x[1]["MEAN_MOTION"]) < 15.2]
    chosen = rng.sample(recs, n_obj)
    out, a_km = [], []
    for _, f, sat in chosen:
        a_km.append((MU / (float(f["MEAN_MOTION"]) * 2 * math.pi / 86400) ** 2) ** (1 / 3))
        base_epoch = dt.datetime.fromisoformat(f["EPOCH"])
        for k in range(n_sets):
            dtmin = k * step_d * 1440
            g = dict(f)
            e = base_epoch + dt.timedelta(days=k * step_d)
            g["EPOCH"] = e.strftime("%Y-%m-%d %H:%M:%S.%f")                      # Space-Track style: a space, not a T
            g["MEAN_ANOMALY"] = (float(f["MEAN_ANOMALY"]) + math.degrees(sat.mdot * dtmin)) % 360
            g["ARG_OF_PERICENTER"] = (float(f["ARG_OF_PERICENTER"]) + math.degrees(sat.argpdot * dtmin)) % 360
            g["RA_OF_ASC_NODE"] = (float(f["RA_OF_ASC_NODE"]) + math.degrees(sat.nodedot * dtmin)) % 360
            g["BSTAR"] = 0.0
            g["MEAN_MOTION_DOT"] = 0.0
            g["MEAN_MOTION_DDOT"] = 0.0
            g["MEAN_MOTION"] = float(f["MEAN_MOTION"]) + rng.gauss(0, S)
            out.append({key: str(v) for key, v in g.items()})                    # everything a string, as Space-Track sends
    return out, float(np.mean(a_km))


def test_recovers_planted_error():
    recs, a_mean = synth()
    d = pathlib.Path(tempfile.mkdtemp())
    with gzip.open(d / "debris_1_2.json.gz", "wt") as f:
        json.dump(recs, f)
    objs, kept, skipped, err = fit_error.load_history(d)
    assert skipped == 0, err
    assert kept == len(recs)
    rows = fit_error.collect(objs, max_age=7.0, max_pairs=400)
    res = fit_error.fit(rows)["debris"]
    want_b = 2 * math.pi * S * a_mean                  # along-track km per day of age
    got = res["fit"]
    sig = lambda c, age: got[c]["a_km"] + got[c]["b_km_per_day"] * age + got[c]["c_km_per_day2"] * age ** 2
    for age in (1.0, 3.0, 6.0):
        print(f"age {age}: planted T {want_b * age:.2f} km | fitted T {sig('T', age):.2f} km | R {sig('R', age):.3f} | N {sig('N', age):.3f}")
        assert abs(sig("T", age) - want_b * age) < 0.15 * want_b * age
        assert sig("R", age) < 0.35 * want_b * age
        assert sig("N", age) < 0.1 * want_b * age
    assert res["gross_outlier_fraction"] == 0.0


def a_km_to_per_day(a):
    return a                                            # along-track km per (rad/day of phase error) is just the radius


def test_epoch_formats_and_garbage():
    base = {k: str(v) for k, v in screen.load(SNAP)[0][1].items()}
    for epoch in ["2026-12-19 21:23:10", "2026-12-19T21:23:10", "2026-12-19 21:23:10.562208"]:
        fit_error.make_sat(dict(base, EPOCH=epoch))
    bad = dict(base)
    del bad["BSTAR"]
    try:
        fit_error.make_sat(bad)
        raise AssertionError("should have failed")
    except KeyError:
        pass


if __name__ == "__main__":
    test_epoch_formats_and_garbage()
    print("ok   test_epoch_formats_and_garbage")
    test_recovers_planted_error()
    print("ok   test_recovers_planted_error")
